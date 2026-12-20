"""Delta table statistics for the tables a job reads (Tier 0, needs SELECT on the tables).

For every run, the version of each input table nearest that run's start is found with
DESCRIBE HISTORY, and its size and file count are rebuilt from the current DESCRIBE DETAIL by
walking the history backwards. The counts for earlier versions are therefore approximate. See
docs/VERIFY.md.
"""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from ..models import RunSnapshot
from ..session import Session

_PART = r"(?:`[^`]+`|[\w\-]+)"
_IDENT = re.compile(rf"^{_PART}(?:\.{_PART}){{1,2}}$")
_KEY_HINT = re.compile(r"(table|tbl|input|source|src|dataset)", re.I)
_SRC_PATTERNS = [
    re.compile(rf"\b(?:from|join)\s+({_PART}(?:\.{_PART}){{1,2}})(?![\w.`])(?!\s+import\b)", re.I),
    re.compile(r"\b(?:read|readStream|spark)\.table\(\s*[\"']([^\"']+)[\"']\s*\)"),
    re.compile(r"DeltaTable\.forName\(\s*\w+\s*,\s*[\"']([^\"']+)[\"']\s*\)"),
]
MAX_TABLES = 10


@dataclass(frozen=True)
class InputTable:
    name: str
    confidence: str  # high | low


def clean_name(name: str) -> str:
    return name.replace("`", "").strip()


def valid_table_name(name: str) -> bool:
    return bool(_IDENT.match(name.strip()))


def _quote(name: str) -> str:
    return ".".join(f"`{p}`" for p in clean_name(name).split("."))


def parse_source(text: str) -> list[str]:
    """Best-effort table names from SQL or notebook source. Only schema-qualified names count."""
    text = re.sub(r"--[^\n]*", "", text)
    found: list[str] = []
    for pat in _SRC_PATTERNS:
        for m in pat.finditer(text):
            n = clean_name(m.group(1))
            if valid_table_name(n) and n.lower() not in {x.lower() for x in found}:
                found.append(n)
    return found


_OWN_TABLE_KEYS = {"history_table", "steps_table"}


def _own_tables(s: Session) -> set[str]:
    cfg = s.cfg
    return {
        clean_name(str(x)).lower()
        for x in (getattr(cfg, "history_table", None), getattr(cfg, "steps_table", None))
        if x
    }


def discover_inputs(s: Session, snap: RunSnapshot) -> tuple[list[InputTable], list[str]]:
    """Explicit argument, then task parameters, then parsed source. Records low confidence."""
    limits: list[str] = []
    if s.inputs:
        out: list[InputTable] = []
        for n in s.inputs:
            if valid_table_name(n):
                out.append(InputTable(clean_name(n), "high"))
            else:
                limits.append(f"Ignored input {n!r}: not a table name like catalog.schema.table.")
        return out[:MAX_TABLES], limits
    found: dict[str, InputTable] = {}
    own = _own_tables(s)
    pools = [t.params for t in snap.tasks] + [snap.job_params]
    for params in pools:
        for k, v in params.items():
            if k in _OWN_TABLE_KEYS or clean_name(v).lower() in own:
                continue  # joblens's own history and steps tables are not job inputs
            if _KEY_HINT.search(k) and valid_table_name(v):
                found.setdefault(clean_name(v).lower(), InputTable(clean_name(v), "high"))
    if found:
        return list(found.values())[:MAX_TABLES], limits
    parsed_any = False
    unreadable: list[str] = []
    for t in snap.tasks:
        path = t.source_path
        if not path or not path.startswith("/") or t.task_type not in ("notebook", "spark_python"):
            continue
        text = _export_source(s, path)
        if text is None:
            unreadable.append(path)
            continue
        parsed_any = True
        for n in parse_source(text):
            if n.lower() not in own:  # the report notebook reads joblens's own tables
                found.setdefault(n.lower(), InputTable(n, "low"))
    if unreadable:
        more = f" and {len(unreadable) - 1} more" if len(unreadable) > 1 else ""
        limits.append(f"Could not read the source of {unreadable[0]}{more} to find input tables.")
    if found:
        limits.append(
            "Input tables were guessed from the notebook source and may be incomplete. "
            "Pass inputs=[...] to be exact."
        )
        return list(found.values())[:MAX_TABLES], limits
    if not parsed_any:
        limits.append(
            "No input tables found. Pass inputs=[...] or name them in a task parameter "
            "such as input_table."
        )
    return [], limits


def _export_source(s: Session, path: str) -> str | None:
    try:
        from databricks.sdk.service.workspace import ExportFormat

        resp = s.w.workspace.export(path, format=ExportFormat.SOURCE)
        return base64.b64decode(resp.content or "").decode("utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        return None


# ------------------------------------------------------------------ table statistics


def _as_dict(row: Any) -> dict[str, Any]:
    if hasattr(row, "asDict"):
        return dict(row.asDict(recursive=True))
    return dict(row)


def _ts_ms(ts: Any) -> int | None:
    if ts is None:
        return None
    if isinstance(ts, datetime):
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)  # Databricks sessions default to UTC
        return int(ts.timestamp() * 1000)
    try:
        return int(ts)
    except (TypeError, ValueError):
        return None


def _num(metrics: dict[str, Any], *names: str) -> float | None:
    for n in names:
        if n in metrics and metrics[n] not in (None, ""):
            try:
                return float(metrics[n])
            except (TypeError, ValueError):
                continue
    return None


_NO_FILE_CHANGE = (
    "VACUUM",
    "SET TBLPROPERTIES",
    "UNSET TBLPROPERTIES",
    "ADD CONSTRAINT",
    "DROP CONSTRAINT",
    "CHANGE COLUMN",
    "ADD COLUMNS",
    "REORG",
    "UPGRADE",
)


def _file_delta(op: str, m: dict[str, Any]) -> tuple[float, float, bool]:
    """(files added minus removed, bytes added minus removed, exact?) for one history entry."""
    op_u = op.upper()
    if any(op_u.startswith(x) for x in _NO_FILE_CHANGE):
        return 0.0, 0.0, True
    added_f = _num(m, "numAddedFiles", "numTargetFilesAdded", "numFiles")
    added_b = _num(m, "numAddedBytes", "numTargetBytesAdded", "numOutputBytes")
    rem_f = _num(m, "numRemovedFiles", "numTargetFilesRemoved")
    rem_b = _num(m, "numRemovedBytes", "numTargetBytesRemoved")
    if added_f is None and added_b is None and rem_f is None and rem_b is None:
        return 0.0, 0.0, False
    exact = added_f is not None and added_b is not None
    # An overwrite that does not report what it removed cannot be undone exactly.
    if "OVERWRITE" in str(m.get("_mode", "")).upper() and rem_f is None:
        exact = False
    return (added_f or 0.0) - (rem_f or 0.0), (added_b or 0.0) - (rem_b or 0.0), exact


@dataclass
class TableHistory:
    versions: list[dict[str, Any]]  # newest first, each with version, ts_ms, operation, metrics
    latest_files: float | None
    latest_bytes: float | None


def fetch_history(spark: Any, table: str) -> TableHistory:
    q = _quote(table)
    hist: list[dict[str, Any]] = []
    for row in spark.sql(f"DESCRIBE HISTORY {q}").collect():
        d = _as_dict(row)
        metrics = {str(k): v for k, v in (d.get("operationMetrics") or {}).items()}
        params = d.get("operationParameters") or {}
        metrics["_mode"] = str(params.get("mode", ""))
        hist.append(
            {
                "version": int(d["version"]),
                "ts_ms": _ts_ms(d.get("timestamp")),
                "operation": str(d.get("operation", "")),
                "metrics": metrics,
            }
        )
    hist.sort(key=lambda h: int(h["version"]), reverse=True)
    detail = [_as_dict(r) for r in spark.sql(f"DESCRIBE DETAIL {q}").collect()]
    files = bytes_ = None
    if detail:
        files = _num(detail[0], "numFiles")
        bytes_ = _num(detail[0], "sizeInBytes")
    return TableHistory(hist, files, bytes_)


def stats_at(h: TableHistory, at_ms: int) -> tuple[dict[str, float], bool] | None:
    """Stats at the version nearest (at or before) at_ms. None if history does not reach it."""
    pick = next((v for v in h.versions if v["ts_ms"] is not None and v["ts_ms"] <= at_ms), None)
    if pick is None:
        return None
    out: dict[str, float] = {}
    exact = True
    m = pick["metrics"]
    rows = _num(m, "numOutputRows")
    if rows is None:
        ins, upd = _num(m, "numTargetRowsInserted"), _num(m, "numTargetRowsUpdated")
        rows = (
            (ins or 0) + (upd or 0)
            if (ins is not None or upd is not None)
            else _num(m, "numUpdatedRows")
        )
    if rows is not None:
        out["rows_written"] = rows
    if h.latest_files is not None and h.latest_bytes is not None:
        files, size = h.latest_files, h.latest_bytes
        for v in h.versions:
            if v["version"] <= pick["version"]:
                break
            df, db, ex = _file_delta(v["operation"], v["metrics"])
            files -= df
            size -= db
            exact = exact and ex
        out["files"] = max(files, 0.0)
        out["bytes"] = max(size, 0.0)
    return out, exact


def enrich_tables(s: Session, snap: RunSnapshot) -> list[str]:
    """Add input.bytes, input.files, input.rows_written (and per-table values) to a run."""
    limits: list[str] = []
    with s.lock:
        if "inputs" not in s.cache:
            s.cache["inputs"], lim = discover_inputs(s, snap)
            limits += lim
    inputs: list[InputTable] = s.cache["inputs"]
    if not inputs:
        return limits
    spark = s.get_spark()
    if spark is None:
        return [*limits, "There is no Spark session, so table statistics were skipped."]
    if snap.start_ms is None:
        return limits
    sums: dict[str, float] = {}
    approx = False
    for t in inputs:
        with s.lock:
            key = f"hist:{t.name.lower()}"
            if key not in s.cache:
                try:
                    s.cache[key] = fetch_history(spark, t.name)
                except Exception as e:  # noqa: BLE001
                    s.cache[key] = f"{type(e).__name__}"
        h = s.cache[key]
        if isinstance(h, str):
            limits.append(f"Could not read the history of table {t.name} ({h}).")
            continue
        got = stats_at(h, snap.start_ms)
        if got is None:
            limits.append(
                f"The history of table {t.name} does not reach back to some of the runs "
                "compared, so those runs have no statistics for it."
            )
            continue
        vals, exact = got
        approx = approx or not exact
        for k, v in vals.items():
            snap.extras[f"input.table.{t.name.lower()}.{k}"] = v
            sums[k] = sums.get(k, 0.0) + v
    for k, v in sums.items():
        snap.extras[f"input.{k}"] = v
    if approx:
        limits.append(
            "File and byte counts for earlier runs are rebuilt from the table history and "
            "may be approximate."
        )
    return limits
