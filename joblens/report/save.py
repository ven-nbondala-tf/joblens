"""Append one row per report to a Delta history table."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from ..models import Report

log = logging.getLogger("joblens")

# (column, Spark DDL type). One source of truth for the row and the table schema.
COLUMNS: list[tuple[str, str]] = [
    ("generated_at", "timestamp"),
    ("job_id", "bigint"),
    ("job_name", "string"),
    ("run_id", "bigint"),
    ("mode", "string"),
    ("compute_type", "string"),
    ("status", "string"),
    ("headline", "string"),
    ("summary", "string"),
    ("top_cause", "string"),
    ("top_confidence", "double"),
    ("duration_s", "double"),
    ("baseline_median_duration_s", "double"),
    ("duration_change_pct", "double"),
    ("cost_value", "double"),
    ("cost_kind", "string"),
    ("cost_change_pct", "double"),
    ("suspects_json", "string"),
    ("metrics_json", "string"),
    ("limitations_json", "string"),
    ("baseline_run_ids", "array<bigint>"),
    ("joblens_version", "string"),
]
DDL = ", ".join(f"{n} {t}" for n, t in COLUMNS)

_TABLE_RE = re.compile(r"^[\w`\-]+(\.[\w`\-]+){0,2}$")


def history_row(r: Report) -> dict[str, Any]:
    """The report as one flat row. Pure: no Spark needed."""
    top = r.suspects[0] if r.suspects else None
    return {
        "generated_at": r.generated_at.replace(tzinfo=None),
        "job_id": r.job_id,
        "job_name": r.job_name,
        "run_id": r.run_id,
        "mode": r.mode,
        "compute_type": r.compute_type,
        "status": r.status,
        "headline": r.headline,
        "summary": r.summary,
        "top_cause": top.rule if top else None,
        "top_confidence": top.confidence if top else None,
        "duration_s": r.duration_s,
        "baseline_median_duration_s": r.baseline_median_duration_s,
        "duration_change_pct": r.duration_change_pct,
        "cost_value": r.cost.value,
        "cost_kind": r.cost.kind,
        "cost_change_pct": r.cost.pct_change,
        "suspects_json": json.dumps([_plain(s) for s in r.suspects], default=str),
        "metrics_json": json.dumps([_plain(m) for m in r.metrics if m.flagged], default=str),
        "limitations_json": json.dumps(r.limitations),
        "baseline_run_ids": list(r.baseline_run_ids),
        "joblens_version": r.joblens_version,
    }


def _plain(obj: Any) -> dict[str, Any]:
    from dataclasses import asdict

    return asdict(obj)


def _active_spark() -> Any:
    from pyspark.sql import SparkSession  # lazy: only needed to write

    spark = SparkSession.getActiveSession()
    return spark if spark is not None else SparkSession.builder.getOrCreate()


def save_report(r: Report, table: str, spark: Any | None = None) -> None:
    """Append the report to `table`, creating it if it does not exist."""
    if not _TABLE_RE.match(table):
        raise ValueError(f"Not a valid table name: {table!r}")
    spark = spark or _active_spark()
    row = history_row(r)
    df = spark.createDataFrame([tuple(row[c] for c, _ in COLUMNS)], schema=DDL)
    df.write.mode("append").saveAsTable(table)
