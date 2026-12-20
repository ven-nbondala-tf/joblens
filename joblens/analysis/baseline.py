"""Choose the runs a target run is compared against."""

from __future__ import annotations

import re
import time
from typing import Any

from .. import fmt
from ..collectors import jobs as jobs_collector
from ..models import RunSnapshot

_UNITS = {"m": 60, "h": 3600, "d": 86400, "w": 7 * 86400}


def parse_duration(text: str) -> float:
    """'24h' -> 86400.0. Accepts m, h, d, w."""
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([mhdw])\s*", text.lower())
    if not m:
        raise ValueError(f"Bad duration {text!r}; use forms like 30m, 24h, 14d")
    return float(m.group(1)) * _UNITS[m.group(2)]


def select_baseline(
    w: Any,
    target: RunSnapshot,
    *,
    n: int = 10,
    since: str | None = None,
    match_params: bool = False,
    job: Any | None = None,
) -> tuple[list[RunSnapshot], list[str]]:
    """Previous successful runs of the same job, newest first. Never raises."""
    limits: list[str] = []
    if target.job_id is None:
        return [], ["The run has no job id, so there is no history to compare with."]
    since_ms = None
    if since:
        try:
            since_ms = int((time.time() - parse_duration(since)) * 1000)
        except ValueError as e:
            limits.append(str(e))
    # Fetch extra ids when filtering by parameters, since some runs will be dropped.
    fetch = n * 3 if match_params else n
    ids, lim = jobs_collector.list_run_ids(
        w,
        target.job_id,
        limit=fetch,
        since_ms=since_ms,
        exclude={target.run_id},
        before_ms=target.start_ms,
    )
    limits += lim
    runs: list[RunSnapshot] = []
    for rid in ids:
        snap, lim = jobs_collector.get_run(w, rid, job)
        limits += lim
        if snap is None:
            continue
        if match_params and snap.job_params != target.job_params:
            continue
        runs.append(snap)
        if len(runs) >= n:
            break
    if len(runs) < 3:
        limits.append(
            f"Only {fmt.plural(len(runs), 'earlier successful run')} found. "
            "Confidence is low with fewer than 3 baseline runs."
        )
    return runs, limits
