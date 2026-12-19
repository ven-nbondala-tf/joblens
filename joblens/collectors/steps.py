"""Step timings written by ``joblens.track`` (Tier 0, needs SELECT on the steps table)."""

from __future__ import annotations

from ..models import RunSnapshot
from ..report.save import _TABLE_RE
from ..session import Session
from .tables import _quote

_MISSING = ("TABLE_OR_VIEW_NOT_FOUND", "cannot be found", "does not exist", "NOT_FOUND")


def enrich_steps(s: Session, snap: RunSnapshot) -> list[str]:
    """Fill ``snap.steps`` (step -> seconds). Silent when nobody uses track() yet."""
    table = s.cfg.steps_table
    if s.cache.get("steps_missing") or not _TABLE_RE.match(table):
        return [] if s.cache.get("steps_missing") else [f"Steps table name {table!r} is not valid."]
    spark = s.get_spark()
    if spark is None:
        return []
    q = (
        f"SELECT step, SUM(duration_s) AS d FROM {_quote(table)} "
        f"WHERE run_id = {int(snap.run_id)} GROUP BY step"
    )
    try:
        rows = spark.sql(q).collect()
    except Exception as e:  # noqa: BLE001
        if any(m in str(e) for m in _MISSING):
            s.cache["steps_missing"] = True  # no steps table: track() was never used
            return []
        return [f"Could not read the steps table ({type(e).__name__})."]
    for row in rows:
        d = row.asDict() if hasattr(row, "asDict") else dict(row)
        if d.get("d") is not None:
            snap.steps[str(d["step"])] = float(d["d"])
    return []
