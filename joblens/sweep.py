"""Check many jobs at once and list the ones that got slower."""

from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from . import fmt
from .analysis.baseline import parse_duration
from .api import _client, diagnose
from .collectors import jobs as jobs_collector
from .models import Report

log = logging.getLogger("joblens")

ORDER = {"regressed": 0, "insufficient_history": 1, "normal": 2, "improved": 3}


@dataclass
class SweepResult:
    reports: list[Report] = field(default_factory=list)
    skipped: list[tuple[int, str]] = field(default_factory=list)  # (job_id, why)
    errors: list[tuple[int, str]] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)

    @property
    def regressed(self) -> list[Report]:
        return [r for r in self.reports if r.status == "regressed"]

    def _rows(self, only_regressed: bool) -> list[tuple[str, str, str, str, str]]:
        rows = []
        for r in self.reports:
            if only_regressed and r.status != "regressed":
                continue
            top = r.suspects[0] if r.suspects else None
            rows.append(
                (
                    str(r.job_id),
                    (r.job_name or "")[:32],
                    r.status.replace("_", " "),
                    fmt.pct(r.duration_change_pct),
                    top.title[:60] if top else "-",
                )
            )
        return rows

    def to_text(self, only_regressed: bool = False) -> str:
        head = ("Job", "Name", "Status", "Change", "Most likely cause")
        rows = [head, *self._rows(only_regressed)]
        widths = [max(len(r[i]) for r in rows) for i in range(5)]
        out = ["  ".join(c.ljust(w) for c, w in zip(r, widths, strict=True)).rstrip() for r in rows]
        out.append("")
        out.append(
            f"{fmt.plural(len(self.reports), 'job')} checked, {len(self.regressed)} regressed, "
            f"{len(self.skipped)} skipped, {len(self.errors)} failed."
        )
        for jid, why in self.errors:
            out.append(f"  job {jid} failed: {why}")
        for lim in self.limitations:
            out.append(f"  note: {lim}")
        return "\n".join(out)

    def to_markdown(self, only_regressed: bool = False) -> str:
        from .report.render_markdown import _gh

        lines = [
            "| Job | Name | Status | Change | Most likely cause |",
            "|---|---|---|---:|---|",
        ]
        for jid, name, status, change, cause in self._rows(only_regressed):
            lines.append(f"| {jid} | {_gh(name)} | {status} | {_gh(change)} | {_gh(cause)} |")
        lines.append("")
        lines.append(
            f"{len(self.reports)} checked, {len(self.regressed)} regressed, "
            f"{len(self.skipped)} skipped, {len(self.errors)} failed."
        )
        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        return {
            "reports": [r.to_dict() for r in self.reports],
            "skipped": [{"job_id": j, "why": w} for j, w in self.skipped],
            "errors": [{"job_id": j, "error": e} for j, e in self.errors],
            "limitations": self.limitations,
        }


def _list_job_ids(w: Any, max_jobs: int) -> tuple[list[int], list[str]]:
    ids: list[int] = []
    try:
        for j in w.jobs.list():
            if getattr(j, "job_id", None) is not None:
                ids.append(int(j.job_id))
            if len(ids) >= max_jobs:
                return ids, [f"Stopped at {max_jobs} jobs. Raise max_jobs to check more."]
    except Exception as e:  # noqa: BLE001
        return ids, [f"Could not list jobs ({type(e).__name__})."]
    return ids, []


def _one(w: Any, job_id: int, since_ms: int, kwargs: dict[str, Any]) -> tuple[str, Any]:
    ids, lim = jobs_collector.list_run_ids(
        w, job_id, limit=1, since_ms=since_ms, only_success=False
    )
    if not ids:
        return "skipped", lim[0] if lim else "no completed run in the window"
    try:
        return "report", diagnose(run_id=ids[0], job_id=job_id, client=w, **kwargs)
    except Exception as e:  # noqa: BLE001
        return "error", f"{type(e).__name__}: {str(e)[:150]}"


def sweep(
    job_ids: list[int] | None = None,
    *,
    since: str = "1d",
    max_jobs: int = 50,
    workers: int = 4,
    only_regressed: bool = False,
    client: Any | None = None,
    **diagnose_kwargs: Any,
) -> SweepResult:
    """Diagnose the latest completed run of each job and rank the results, worst first.

    Without ``job_ids`` it checks the jobs you can see, up to ``max_jobs``. Only runs that
    started within ``since`` (for example ``"1d"`` or ``"7d"``) are checked. One job failing never
    stops the others. Each diagnosis reads one run plus its baseline, so keep ``max_jobs`` and
    ``workers`` modest to stay within API rate limits.
    """
    w = _client(client)
    res = SweepResult()
    ids = list(dict.fromkeys(job_ids)) if job_ids else None
    if ids is None:
        ids, lim = _list_job_ids(w, max_jobs)
        res.limitations += lim
    since_ms = int((time.time() - parse_duration(since)) * 1000)
    diagnose_kwargs.setdefault("collectors", True)
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        outcomes = list(pool.map(lambda j: (j, *_one(w, j, since_ms, diagnose_kwargs)), ids))
    for job_id, kind, value in outcomes:
        if kind == "report":
            res.reports.append(value)
        elif kind == "skipped":
            res.skipped.append((job_id, value))
        else:
            res.errors.append((job_id, value))
    res.reports.sort(
        key=lambda r: (
            ORDER.get(r.status, 9),
            -(r.suspects[0].score if r.suspects else 0.0),
            -(r.duration_change_pct or 0.0),
        )
    )
    if only_regressed:
        res.reports = res.regressed
    return res
