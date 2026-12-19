"""Robust comparison of a target run against baseline runs."""

from __future__ import annotations

import statistics
from collections import Counter
from dataclasses import dataclass

from ..config import Config
from ..models import MetricDiff, RunSnapshot


@dataclass
class Val:
    value: float | str
    scope: str
    kind: str  # numeric | categorical
    unit: str = ""


MIN_ABS = {"bytes": 1_048_576.0, "rows": 1.0, "files": 1.0}


def extract(run: RunSnapshot, keys: set[str] | None = None) -> dict[str, Val]:
    """Flatten one run into named metrics.

    keys restricts task-level and summed metrics to those tasks (used in in_job mode, where the
    target run is still going and only finished tasks are comparable).
    """
    out: dict[str, Val] = {}
    tasks = [t for t in run.tasks if keys is None or t.task_key in keys]
    if keys is None and run.wall_s:
        out["wall_s"] = Val(run.wall_s, "job", "numeric", "s")
    durs = [t.duration_s for t in tasks if t.duration_s is not None]
    if durs:
        out["tasks_total_s"] = Val(sum(durs), "job", "numeric", "s")
    out["queue_total_s"] = Val(run.queue_s + sum(t.queue_s for t in tasks), "job", "numeric", "s")
    out["setup_total_s"] = Val(run.setup_s + sum(t.setup_s for t in tasks), "job", "numeric", "s")
    if durs:
        exec_s = sum(t.duration_s - t.setup_s for t in tasks if t.duration_s is not None)
        out["exec_total_s"] = Val(max(exec_s, 0.0), "job", "numeric", "s")
    for t in tasks:
        sc = f"task:{t.task_key}"
        if t.duration_s is not None:
            out[f"task.{t.task_key}.duration_s"] = Val(t.duration_s, sc, "numeric", "s")
        out[f"task.{t.task_key}.queue_s"] = Val(t.queue_s, sc, "numeric", "s")
        out[f"task.{t.task_key}.setup_s"] = Val(t.setup_s, sc, "numeric", "s")
        out[f"task.{t.task_key}.compute_kind"] = Val(t.compute_kind, sc, "categorical")
        for k, v in t.compute.items():
            out[f"task.{t.task_key}.{k}"] = Val(v, sc, "categorical")
    if run.git_commit:
        out["git.commit"] = Val(run.git_commit, "job", "categorical")
    if run.performance_target:
        out["performance_target"] = Val(run.performance_target, "job", "categorical")
    for k, num in run.extras.items():
        unit = (
            "bytes"
            if k.endswith("bytes")
            else "rows"
            if k.endswith("rows")
            else ("files" if k.endswith("files") else ("s" if k.endswith("_s") else ""))
        )
        out[k] = Val(num, "input" if k.startswith("input.") else "job", "numeric", unit)
    for k, s in run.attrs.items():
        out[k] = Val(s, "job", "categorical")
    return out


def _numeric(name: str, v: Val, base: list[float], cfg: Config) -> MetricDiff:
    target = float(v.value)
    med = statistics.median(base)
    mad = statistics.median([abs(x - med) for x in base])
    # A floor on the scale stops a flat history (MAD 0) from turning noise into a huge z-score.
    scale = max(1.4826 * mad, 0.05 * abs(med), 1e-9)
    z = (target - med) / scale
    pct = ((target - med) / med * 100.0) if med else None
    ratio = (target / med) if med else None
    big = abs(z) > cfg.z_threshold or (
        ratio is not None
        and (ratio > cfg.ratio_threshold or (ratio > 0 and ratio < 1 / cfg.ratio_threshold))
    )
    min_abs = cfg.min_abs_change_s if v.unit == "s" else MIN_ABS.get(v.unit, 0.0)
    enough = abs(target - med) >= min_abs and (pct is None or abs(pct) >= cfg.min_pct_change)
    flagged = bool(big and enough)
    return MetricDiff(
        name=name,
        scope=v.scope,
        kind="numeric",
        unit=v.unit,
        baseline=med,
        baseline_mad=mad,
        target=target,
        pct_change=pct,
        robust_z=z,
        flagged=flagged,
        direction=("up" if target > med else "down") if flagged else "",
    )


def _categorical(name: str, v: Val, base: list[str]) -> MetricDiff:
    mode = Counter(base).most_common(1)[0][0]
    target = str(v.value)
    flagged = target not in set(base)
    return MetricDiff(
        name=name,
        scope=v.scope,
        kind="categorical",
        baseline=mode,
        target=target,
        flagged=flagged,
        direction="changed" if flagged else "",
    )


def compare(
    target: dict[str, Val], baselines: list[dict[str, Val]], cfg: Config
) -> list[MetricDiff]:
    """One MetricDiff per metric that has a target value and at least one baseline value."""
    diffs: list[MetricDiff] = []
    for name, v in target.items():
        series = [b[name].value for b in baselines if name in b and b[name].kind == v.kind]
        if not series:
            continue
        if v.kind == "numeric":
            diffs.append(_numeric(name, v, [float(x) for x in series], cfg))
        else:
            diffs.append(_categorical(name, v, [str(x) for x in series]))
    diffs.sort(key=lambda d: (not d.flagged, d.scope != "job", d.name))
    return diffs
