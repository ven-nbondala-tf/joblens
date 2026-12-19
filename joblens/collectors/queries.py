"""SQL statements a run issued, from the query history API (Tier 0 for warehouses and serverless).

Statements are matched to the run through ``query_source.job_info`` and fingerprinted, so the
same statement can be compared across runs. Compute-seconds is ``task_total_time_ms``: the total
time spent by tasks, which tracks how much compute a statement used better than elapsed time.
"""

from __future__ import annotations

import time
from typing import Any

from ..analysis.fingerprint import fingerprint, safe_preview
from ..models import RunSnapshot
from ..session import Session

PAGE = 250
MAX_PAGES = 8
SLACK_MS = 60_000


def _src(q: Any) -> Any:
    return getattr(getattr(q, "query_source", None), "job_info", None)


def _status(q: Any) -> str:
    st = getattr(q, "status", None)
    return str(getattr(st, "value", st) or "")


def _list(s: Session, start_ms: int, end_ms: int) -> list[Any]:
    from databricks.sdk.service.sql import QueryFilter, TimeRange

    flt = QueryFilter(query_start_time_range=TimeRange(start_time_ms=start_ms, end_time_ms=end_ms))
    out: list[Any] = []
    token: str | None = None
    for _ in range(MAX_PAGES):
        resp = s.w.query_history.list(
            filter_by=flt, include_metrics=True, max_results=PAGE, page_token=token
        )
        out.extend(getattr(resp, "res", None) or [])
        token = getattr(resp, "next_page_token", None)
        if not getattr(resp, "has_next_page", False) or not token:
            break
    return out


def aggregate(queries: list[Any], store_text: bool) -> dict[str, dict[str, Any]]:
    """fingerprint -> count, elapsed seconds, compute seconds, bytes read, preview."""
    agg: dict[str, dict[str, Any]] = {}
    for q in queries:
        text = getattr(q, "query_text", None)
        if not text:
            continue
        fp = fingerprint(text)
        m = getattr(q, "metrics", None)
        total_ms = float(getattr(m, "total_time_ms", None) or getattr(q, "duration", None) or 0)
        task_ms = float(getattr(m, "task_total_time_ms", None) or 0)
        a = agg.setdefault(
            fp,
            {
                "count": 0,
                "total_s": 0.0,
                "compute_s": 0.0,
                "read_bytes": 0.0,
                "spill_bytes": 0.0,
                "failed": 0,
                "preview": (safe_preview(text) if store_text else None)
                or f"{str(getattr(q, 'statement_type', '') or 'SQL')} statement {fp}",
            },
        )
        a["count"] += 1
        a["total_s"] += total_ms / 1000.0
        a["compute_s"] += task_ms / 1000.0
        a["read_bytes"] += float(getattr(m, "read_bytes", None) or 0)
        a["spill_bytes"] += float(getattr(m, "spill_to_disk_bytes", None) or 0)
        a["failed"] += 1 if _status(q) == "FAILED" else 0
    return agg


def enrich_queries(s: Session, snap: RunSnapshot) -> list[str]:
    """Fill ``snap.statements`` and the ``queries.*`` totals. Skips runs with no SQL compute."""
    if snap.start_ms is None or not any(
        t.compute_kind in ("serverless", "warehouse") for t in snap.tasks
    ):
        return []
    end = snap.end_ms or int(time.time() * 1000)
    try:
        found = _list(s, snap.start_ms - SLACK_MS, end + SLACK_MS)
    except Exception as e:  # noqa: BLE001
        return [
            f"Could not read query history ({type(e).__name__}). It needs CAN VIEW on the "
            "warehouse or access to your own queries."
        ]
    run_ids = {snap.run_id} | {t.run_id for t in snap.tasks if t.run_id}
    mine = [
        q
        for q in found
        if (j := _src(q)) is not None
        and ({getattr(j, "job_run_id", None), getattr(j, "job_task_run_id", None)} & run_ids)
    ]
    if not mine:
        why = (
            "no statement in the history is linked to this run" if found else "it returned nothing"
        )
        return [f"Query history was read but {why}, so statement checks were skipped."]
    snap.statements = aggregate(mine, s.cfg.store_sql_text)
    snap.extras["queries.count"] = float(sum(a["count"] for a in snap.statements.values()))
    snap.extras["queries.total_s"] = sum(a["total_s"] for a in snap.statements.values())
    snap.extras["queries.spill_bytes"] = sum(a["spill_bytes"] for a in snap.statements.values())
    snap.extras["queries.compute_s"] = sum(a["compute_s"] for a in snap.statements.values())
    limits = []
    if len(found) >= PAGE * MAX_PAGES:
        limits.append(
            "Query history was cut off at the page limit, so some statements are missing."
        )
    return limits
