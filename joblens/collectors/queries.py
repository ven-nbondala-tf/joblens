"""SQL statements a run issued (Tier 0 for warehouses and serverless).

Two sources, in this order:

1. ``system.query.history`` (the system table), read with Spark inside a notebook or job, or
   through a SQL warehouse when you pass ``warehouse_id``. This is the only source that lists SQL
   issued by serverless notebook tasks, and it carries the job run id directly.
2. The query history REST API, which needs no setup but lists only warehouse statements and
   matches a run through its task run id.

Statements are fingerprinted so the same statement can be compared across runs. Compute-seconds
is the total task time, which tracks how much compute a statement used better than elapsed time.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from ..analysis.fingerprint import fingerprint, safe_preview
from ..models import RunSnapshot
from ..report.save import _TABLE_RE
from ..session import Session
from .tables import _quote

PAGE = 250
MAX_PAGES = 8
SLACK_MS = 60_000


MAX_ROWS = 5000
WAREHOUSE_WAIT = "30s"
WINDOW_PAD_MS = 3_600_000  # statements can start a little before or end after the run's times


def window(snaps: list[RunSnapshot]) -> tuple[int, int] | None:
    """(start_ms, end_ms) covering every run, padded. None if no run has a start time."""
    starts = [x.start_ms for x in snaps if x.start_ms]
    if not starts:
        return None
    ends = [x.end_ms or int(time.time() * 1000) for x in snaps if x.start_ms]
    return min(starts) - WINDOW_PAD_MS, max(ends) + WINDOW_PAD_MS


@dataclass(frozen=True)
class Stmt:
    text: str
    kind: str
    failed: bool
    total_ms: float
    task_ms: float
    read_bytes: float
    spill_bytes: float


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


def _f(x: Any) -> float:
    try:
        return float(x or 0)
    except (TypeError, ValueError):
        return 0.0


def _from_rest(q: Any) -> Stmt | None:
    text = getattr(q, "query_text", None)
    if not text:
        return None
    m = getattr(q, "metrics", None)
    return Stmt(
        text=text,
        kind=str(getattr(q, "statement_type", "") or "SQL"),
        failed=_status(q) == "FAILED",
        total_ms=_f(getattr(m, "total_time_ms", None) or getattr(q, "duration", None)),
        task_ms=_f(getattr(m, "task_total_time_ms", None)),
        read_bytes=_f(getattr(m, "read_bytes", None)),
        spill_bytes=_f(getattr(m, "spill_to_disk_bytes", None)),
    )


_NAMES = [
    "statement_text",
    "statement_type",
    "execution_status",
    "total_duration_ms",
    "total_task_duration_ms",
    "read_bytes",
    "spilled_local_bytes",
]
COLUMNS = ", ".join(_NAMES) + ", query_source.job_info.job_run_id AS job_run_id"


def _from_row(row: Any) -> Stmt | None:
    if hasattr(row, "asDict"):
        row = row.asDict()
    vals = [row.get(n) for n in _NAMES] if isinstance(row, dict) else list(row)
    text = vals[0]
    if not text:
        return None
    return Stmt(
        text=str(text),
        kind=str(vals[1] or "SQL"),
        failed=str(vals[2] or "").upper() == "FAILED",
        total_ms=_f(vals[3]),
        task_ms=_f(vals[4]),
        read_bytes=_f(vals[5]),
        spill_bytes=_f(vals[6]),
    )


def _run_sql(s: Session, sql: str) -> list[Any] | None:
    """Rows from Spark if there is a session, else from a SQL warehouse, else None."""
    spark = s.get_spark()
    if spark is not None:
        return list(spark.sql(sql).collect())
    wh = s.cfg.warehouse_id
    if not wh:
        return None
    from databricks.sdk.service.sql import ExecuteStatementRequestOnWaitTimeout, StatementState

    r = s.w.statement_execution.execute_statement(
        warehouse_id=wh,
        statement=sql,
        wait_timeout=WAREHOUSE_WAIT,
        on_wait_timeout=ExecuteStatementRequestOnWaitTimeout.CANCEL,
    )
    if r.status is None or r.status.state != StatementState.SUCCEEDED:
        state = getattr(getattr(r.status, "state", None), "value", "unknown")
        raise RuntimeError(f"the warehouse did not finish the query ({state})")
    return list(r.result.data_array or []) if r.result else []


def _fetch(
    s: Session, run_ids: list[int], span: tuple[int, int] | None = None
) -> dict[int, list[Stmt]] | None:
    """One query for several runs. None if there is no way to read the system table.

    ``span`` limits the scan to the runs' time range, so the query does not read the whole
    account's history.
    """
    view = s.cfg.query_history_view
    if not _TABLE_RE.match(view):
        raise ValueError(f"query_history_view {view!r} is not a valid table name")
    ids = ", ".join(f"'{int(r)}'" for r in run_ids)
    limit = MAX_ROWS * max(1, len(run_ids))
    when = (
        f"start_time >= timestamp_millis({int(span[0])}) "
        f"AND start_time < timestamp_millis({int(span[1])}) AND "
        if span
        else ""
    )
    sql = (
        f"SELECT {COLUMNS} FROM {_quote(view)} "
        f"WHERE {when}query_source.job_info.job_run_id IN ({ids}) LIMIT {limit}"
    )
    rows = _run_sql(s, sql)
    if rows is None:
        return None
    out: dict[int, list[Stmt]] = {r: [] for r in run_ids}
    for row in rows:
        st = _from_row(row)
        rid = _row_run_id(row)
        if st is not None and rid in out:
            out[rid].append(st)
    if len(rows) >= limit:
        s.cache["stmts_cut"] = True
    return out


def _row_run_id(row: Any) -> int | None:
    if hasattr(row, "asDict"):
        row = row.asDict()
    v = row.get("job_run_id") if isinstance(row, dict) else list(row)[-1]
    if v is None:
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def prefetch(s: Session, snaps: list[RunSnapshot]) -> None:
    """Read the statements of every run in one query, so each run does not cost a round trip."""
    ids = [
        x.run_id
        for x in snaps
        if x.start_ms is not None
        and any(t.compute_kind in ("serverless", "warehouse") for t in x.tasks)
    ]
    if not ids:
        return
    try:
        got = _fetch(s, ids, window([x for x in snaps if x.run_id in ids]))
    except Exception as e:  # noqa: BLE001
        s.cache["stmts_error"] = e
        return
    if got is not None:
        s.cache["stmts"] = got


def _from_system_table(s: Session, snap: RunSnapshot) -> list[Stmt] | None:
    """Statements of this run from the system table, or None if there is no way to read it."""
    if "stmts_error" in s.cache:
        raise s.cache["stmts_error"]
    cached = s.cache.get("stmts")
    if cached is not None and snap.run_id in cached:
        return list(cached[snap.run_id])
    got = _fetch(s, [snap.run_id], window([snap]))
    return None if got is None else got[snap.run_id]


def aggregate(stmts: list[Stmt], store_text: bool) -> dict[str, dict[str, Any]]:
    """fingerprint -> count, elapsed seconds, compute seconds, bytes read, preview."""
    agg: dict[str, dict[str, Any]] = {}
    for st in stmts:
        fp = fingerprint(st.text)
        a = agg.setdefault(
            fp,
            {
                "count": 0,
                "total_s": 0.0,
                "compute_s": 0.0,
                "read_bytes": 0.0,
                "spill_bytes": 0.0,
                "failed": 0,
                "preview": (safe_preview(st.text) if store_text else None)
                or f"{st.kind} statement {fp}",
            },
        )
        a["count"] += 1
        a["total_s"] += st.total_ms / 1000.0
        a["compute_s"] += st.task_ms / 1000.0
        a["read_bytes"] += st.read_bytes
        a["spill_bytes"] += st.spill_bytes
        a["failed"] += 1 if st.failed else 0
    return agg


def _store(snap: RunSnapshot, stmts: list[Stmt], store_text: bool) -> None:
    snap.statements = aggregate(stmts, store_text)
    vals = snap.statements.values()
    snap.extras["queries.count"] = float(sum(a["count"] for a in vals))
    snap.extras["queries.total_s"] = sum(a["total_s"] for a in vals)
    snap.extras["queries.spill_bytes"] = sum(a["spill_bytes"] for a in vals)
    snap.extras["queries.compute_s"] = sum(a["compute_s"] for a in vals)


def _from_history_api(s: Session, snap: RunSnapshot) -> tuple[list[Stmt], list[str]]:
    end = snap.end_ms or int(time.time() * 1000)
    found = _list(s, (snap.start_ms or 0) - SLACK_MS, end + SLACK_MS)
    run_ids = {snap.run_id} | {t.run_id for t in snap.tasks if t.run_id}
    mine = [
        q
        for q in found
        if (j := _src(q)) is not None
        and ({getattr(j, "job_run_id", None), getattr(j, "job_task_run_id", None)} & run_ids)
    ]
    limits = []
    if len(found) >= PAGE * MAX_PAGES:
        limits.append(
            "Query history was cut off at the page limit, so some statements are missing."
        )
    return [st for q in mine if (st := _from_rest(q)) is not None], limits


def enrich_queries(s: Session, snap: RunSnapshot) -> list[str]:
    """Fill ``snap.statements`` and the ``queries.*`` totals. Skips runs with no SQL compute."""
    if snap.start_ms is None or not any(
        t.compute_kind in ("serverless", "warehouse") for t in snap.tasks
    ):
        return []
    limits: list[str] = []
    try:
        stmts = _from_system_table(s, snap)
    except Exception as e:  # noqa: BLE001
        stmts = None
        limits.append(
            f"Could not read {s.cfg.query_history_view} ({type(e).__name__}), so the query "
            "history API was used instead. It lists fewer statements."
        )
    if stmts:
        _store(snap, stmts, s.cfg.store_sql_text)
        if s.cache.get("stmts_cut") and not s.cache.get("cut_said"):
            s.cache["cut_said"] = True
            limits.append(
                "The statement query hit its row limit, so some statements may be missing for "
                "some of the runs compared."
            )
        return limits
    via_system = stmts is not None  # table read fine, this run just has no rows in it
    try:
        stmts, lim = _from_history_api(s, snap)
    except Exception as e:  # noqa: BLE001
        return [
            *limits,
            f"Could not read query history ({type(e).__name__}). It needs CAN VIEW on the "
            "warehouse or access to your own queries.",
        ]
    limits += lim
    if stmts:
        _store(snap, stmts, s.cfg.store_sql_text)
        return limits
    if via_system:
        recent = snap.end_ms is None or time.time() * 1000 - snap.end_ms < 2 * 3_600_000
        limits.append(
            f"system.query.history has no statements for run {snap.run_id} yet. It can lag by "
            f"several minutes. Run diagnose(run_id={snap.run_id}) again in about 15 minutes to "
            "include SQL statements."
            if recent
            else f"system.query.history has no statements for run {snap.run_id}. Tasks that run "
            "no SQL have none."
        )
    else:
        limits.append(
            "No statements were found through the query history API, which does not list SQL "
            "from serverless notebook tasks. Run joblens in a notebook or pass warehouse_id to "
            "read system.query.history, so statement checks can run."
        )
    return limits
