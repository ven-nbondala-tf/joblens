"""Entry-point orchestration: diagnose()."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from . import fmt, narrate, narrate_llm
from .analysis import baseline as baseline_mod
from .analysis import compare as compare_mod
from .analysis import statements as statements_mod
from .analysis import steps as steps_mod
from .collectors import billing as billing_collector
from .collectors import clusters as clusters_collector
from .collectors import cost as cost_collector
from .collectors import eventlogs as eventlogs_collector
from .collectors import jobs as jobs_collector
from .collectors import queries as queries_collector
from .collectors import steps as steps_collector
from .collectors import tables as tables_collector
from .config import Config, get_config
from .errors import JoblensError
from .models import CostInfo, Report, RunSnapshot
from .rules import Ctx, run_rules
from .session import Session

log = logging.getLogger("joblens")

# Optional collectors (tables, queries, steps, ...) register here. Each one adds numbers and
# labels to a RunSnapshot (extras, attrs) and returns its limitations. They must never raise,
# and a failure is caught here as well.
Enricher = Callable[[Any, RunSnapshot, Config], list[str]]
ENRICHERS: list[Enricher] = []


def _client(client: Any | None) -> Any:
    if client is not None:
        return client
    from databricks.sdk import WorkspaceClient

    return WorkspaceClient()


def _compute_type(run: RunSnapshot, keys: set[str] | None) -> str:
    kinds = {
        "serverless" if t.compute_kind == "warehouse" else t.compute_kind
        for t in run.tasks
        if keys is None or t.task_key in keys
    } - {"unknown"}
    if not kinds:
        return "unknown"
    return kinds.pop() if len(kinds) == 1 else "mixed"


def _cost(target: RunSnapshot, baselines: list[RunSnapshot]) -> CostInfo:
    import statistics

    for key, kind, unit in (
        ("cost.billed_usd", "exact", "USD"),
        ("cost.estimated_usd", "estimated", "USD"),
        ("cost.node_hours", "relative", "node-hours"),
        ("queries.compute_s", "relative", "compute-seconds"),
    ):
        if key not in target.extras:
            continue
        base = [b.extras[key] for b in baselines if key in b.extras]
        value = target.extras[key]
        med = statistics.median(base) if base else None
        pct = ((value - med) / med * 100.0) if med else None
        vs = f" ({fmt.vs_usual(pct)})" if pct is not None else ""
        if kind == "exact":
            text = (
                f"Billed cost: ${value:,.2f} at list price{vs}. Excludes discounts and cloud "
                "infrastructure."
            )
        elif kind == "estimated":
            text = (
                f"Estimated cost: ${value:,.2f}{vs}, an estimate from your rates file, not a bill."
            )
        elif unit == "node-hours":
            text = (
                f"{fmt.number(value)} node-hours{vs}. This is compute used, not dollars. "
                "Pass a rates file for a dollar estimate."
            )
        else:
            text = f"{fmt.seconds(value)} of SQL compute{vs}. This is compute used, not dollars."
        # SQL compute says little about a run that spends most of its time outside SQL.
        minor = unit == "compute-seconds" and value < 0.25 * (target.wall_s or 0)
        if minor:
            text += " Most of this run's time was spent outside SQL, so this is only part of it."
        return CostInfo(
            kind=kind,
            label=text,
            value=value,
            baseline_value=med,
            pct_change=pct,
            unit=unit,
            representative=not minor,
        )
    return CostInfo()


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out = []
    for i in items:
        if i not in seen:
            seen.add(i)
            out.append(i)
    return out


def _failure_report(
    job_id: int | None, run_id: int | None, mode: str, why: str, limits: list[str]
) -> Report:
    return Report(
        job_id=job_id or 0,
        job_name="",
        run_id=run_id or 0,
        mode=mode,
        compute_type="unknown",
        status="insufficient_history",
        headline="joblens could not analyse this run",
        summary="joblens could not analyse this run. The job itself is not affected.",
        limitations=_dedupe([*limits, why]),
    )


def _diagnose(
    *,
    job_id: int | None,
    run_id: int | None,
    mode: str,
    cfg: Config,
    baseline_since: str | None,
    match_params: bool,
    self_task_key: str | None,
    client: Any | None,
    inputs: list[str] | None = None,
    spark: Any | None = None,
    collectors: bool = True,
    baseline_run_ids: list[int] | None = None,
) -> Report:
    limits: list[str] = []
    w = _client(client)

    if run_id is None:
        if job_id is None:
            raise JoblensError("Pass job_id or run_id.")
        run_id, lim = jobs_collector.latest_completed_run_id(w, job_id)
        limits += lim
        if run_id is None:
            raise JoblensError("; ".join(lim) or "No completed run found.")

    job = None
    if job_id is not None:
        job, lim = jobs_collector.get_job(w, job_id)
        limits += lim
    target, lim = jobs_collector.get_run(w, run_id, job)
    limits += lim
    if target is None:
        raise JoblensError("; ".join(lim) or f"Run {run_id} could not be read.")
    if job is None and target.job_id is not None:
        job, lim = jobs_collector.get_job(w, target.job_id)
        limits += lim
        if job is not None:
            target, _ = jobs_collector.get_run(w, run_id, job)
            assert target is not None
    job_id = target.job_id if target.job_id is not None else job_id

    # A run that is still going (in_job mode, or ad hoc on a live run): compare finished tasks.
    keys: set[str] | None = None
    if mode == "in_job" or target.in_progress:
        keys = {t.task_key for t in target.tasks if t.completed and t.task_key != self_task_key}
        if mode != "in_job":
            limits.append("The run is still in progress, so only its finished tasks are compared.")
        if not keys:
            limits.append("No task has finished yet, so there is nothing to compare.")
    if target.result_state not in (None, "SUCCESS") and not target.in_progress:
        limits.append(
            f"The target run ended with {target.result_state}. Durations of a failed run "
            "may not be comparable."
        )

    if baseline_run_ids:
        baselines = []
        for rid in baseline_run_ids:
            if rid == run_id:
                continue
            snap, lim = jobs_collector.get_run(w, rid, job)
            limits += lim
            if snap is not None:
                baselines.append(snap)
        if len(baselines) < 3:
            limits.append(
                f"Comparing with {fmt.plural(len(baselines), 'chosen run')}. Confidence is low "
                "with fewer than 3 baseline runs."
            )
    else:
        baselines, lim = baseline_mod.select_baseline(
            w, target, n=cfg.baseline, since=baseline_since, match_params=match_params, job=job
        )
        limits += lim
    if keys:
        usable = [b for b in baselines if keys <= {t.task_key for t in b.tasks}]
        if len(usable) < len(baselines):
            limits.append(
                f"{fmt.plural(len(baselines) - len(usable), 'earlier run')} lacked some of the "
                "tasks being compared and were left out."
            )
        baselines = usable

    session = Session(w=w, cfg=cfg, job=job, inputs=inputs, spark=spark)
    for snap in [target, *baselines]:
        if collectors and snap is target:
            try:
                queries_collector.prefetch(session, [target, *baselines])
                billing_collector.prefetch(session, [target, *baselines])
            except Exception:  # noqa: BLE001 - enrich_queries reports its own failures
                pass
        if collectors:
            steps: list[tuple[str, Callable[[RunSnapshot], list[str]]]] = [
                ("table statistics", lambda r: tables_collector.enrich_tables(session, r)),
                ("cluster events", lambda r: clusters_collector.enrich_clusters(session, r)),
                ("query history", lambda r: queries_collector.enrich_queries(session, r)),
                ("tracked steps", lambda r: steps_collector.enrich_steps(session, r)),
                ("event logs", lambda r: eventlogs_collector.enrich_eventlogs(session, r)),
                (
                    "billing",
                    lambda r: billing_collector.enrich_billing(session, r, is_target=r is target),
                ),
                ("cost", lambda r: cost_collector.enrich_cost(r, cfg)),
            ]
            for name, step in steps:
                try:
                    limits += step(snap)
                except Exception as e:  # noqa: BLE001
                    limits.append(f"The {name} source failed and was skipped ({type(e).__name__}).")
        for enricher in ENRICHERS:
            try:
                limits += enricher(w, snap, cfg)
            except Exception as e:  # noqa: BLE001
                limits.append(f"A data source failed and was skipped ({type(e).__name__}).")

    low_history = len(baselines) < 3
    t_vals = compare_mod.extract(target, keys)
    b_vals = [compare_mod.extract(b, keys) for b in baselines]
    metrics = compare_mod.compare(t_vals, b_vals, cfg) if baselines else []
    if not any(m.scope == "input" for m in metrics):
        limits.append(
            "No input size data was available, so data growth and file counts could not be checked."
        )

    stmt_diffs = statements_mod.diff_statements(target, baselines, cfg)
    step_diffs = steps_mod.diff_steps(target, baselines, cfg)
    ctx = Ctx(
        target,
        baselines,
        metrics,
        cfg,
        mode=mode,
        low_history=low_history,
        statements=stmt_diffs,
        steps=step_diffs,
    )
    suspects, lim = run_rules(ctx)
    limits += lim

    p = ctx.primary
    pct = p.pct_change if p else None
    target_s = float(p.target) if p and p.target is not None else None
    base_s = float(p.baseline) if p and p.baseline is not None else None
    if not baselines or p is None:
        status = "insufficient_history"
    elif ctx.slower:
        status = "regressed"
    elif p.flagged and p.direction == "down":
        status = "improved"
    else:
        status = "normal"

    flagged = [m for m in metrics if m.flagged]
    report = Report(
        job_id=int(job_id or 0),
        job_name=target.job_name,
        run_id=run_id,
        mode=mode,
        compute_type=_compute_type(target, keys),
        status=status,
        headline=narrate.headline(status, pct, target_s, base_s),
        summary=narrate.summarize(
            status,
            pct,
            target_s,
            base_s,
            suspects,
            flagged,
            low_history,
            _compute_type(target, keys),
        ),
        suspects=suspects,
        metrics=metrics,
        statements=stmt_diffs,
        steps=step_diffs,
        cost=_cost(target, baselines),
        baseline_run_ids=[b.run_id for b in baselines],
        limitations=_dedupe(limits),
        run_page_url=target.run_page_url,
        duration_s=target_s,
        baseline_median_duration_s=base_s,
        duration_change_pct=pct,
    )
    report.limitations = _dedupe(
        [*report.limitations, *narrate_llm.narrate_with_llm(w, report, cfg)]
    )
    return report


def diagnose(
    job_id: int | None = None,
    run_id: int | None = None,
    *,
    baseline: int | None = None,
    baseline_since: str | None = None,
    match_params: bool = False,
    mode: str = "adhoc",
    self_task_key: str | None = None,
    warn_if_slower_pct: float | None = None,
    client: Any | None = None,
    inputs: list[str] | None = None,
    spark: Any | None = None,
    collectors: bool = True,
    baseline_run_ids: list[int] | None = None,
    **config_overrides: Any,
) -> Report:
    """Explain why a job run was slower or more expensive than usual.

    In ``mode="in_job"`` this never raises: any failure becomes a Report that lists what went
    wrong. In every other mode, an unusable input (no auth, unknown run) raises JoblensError.
    """
    cfg = get_config(baseline=baseline, warn_if_slower_pct=warn_if_slower_pct, **config_overrides)
    try:
        return _diagnose(
            job_id=job_id,
            run_id=run_id,
            mode=mode,
            cfg=cfg,
            baseline_since=baseline_since,
            match_params=match_params,
            self_task_key=self_task_key,
            client=client,
            inputs=inputs,
            spark=spark,
            collectors=collectors,
            baseline_run_ids=baseline_run_ids,
        )
    except Exception as e:  # noqa: BLE001
        if mode != "in_job":
            raise
        log.warning("joblens failed in in_job mode: %s", e)
        return _failure_report(
            job_id, run_id, mode, f"joblens hit an error: {type(e).__name__}: {str(e)[:150]}", []
        )


def compare(baseline_run_id: int | list[int], run_id: int, **kwargs: Any) -> Report:
    """Explain how ``run_id`` differs from one chosen run (or a list of chosen runs).

    Use this to compare a bad run with a specific good one. With a single baseline run the
    confidence of every suspect is capped, because one run says nothing about normal variation.
    """
    ids = [baseline_run_id] if isinstance(baseline_run_id, int) else list(baseline_run_id)
    return diagnose(run_id=run_id, baseline_run_ids=ids, **kwargs)
