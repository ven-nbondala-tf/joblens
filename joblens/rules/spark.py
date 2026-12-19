"""Rules that need Spark-level numbers: data skew and disk spill."""

from __future__ import annotations

from typing import Any

from ..models import Suspect
from .base import Ctx

MIN_SKEW_RATIO = 5.0
MIN_STRAGGLER_S = 30.0
MIN_SPILL_BYTES = 256 * 1024**2


def data_skew(ctx: Ctx) -> list[Suspect]:
    ratio, strag = ctx.get("spark.skew_ratio"), ctx.get("spark.straggler_s")
    if not ctx.slower or ratio is None or strag is None or ratio.target is None:
        return []
    if not (ratio.flagged and ratio.direction == "up"):
        return []
    if float(ratio.target) < MIN_SKEW_RATIO or float(strag.target or 0) < MIN_STRAGGLER_S:
        return []
    added = float(strag.target or 0) - float(strag.baseline or 0)
    total = ctx.total_delta_s
    share = max(0.0, min(1.0, added / total)) if total and total > 0 else None
    return [
        Suspect(
            rule="data_skew",
            title=f"One task took {float(ratio.target):.0f} times the typical task time in a stage",
            confidence=ctx.confidence(0.7),
            explained_share=share,
            evidence={
                "skew_ratio": {"before": ratio.baseline, "after": ratio.target},
                "straggler_s": {"before": strag.baseline, "after": strag.target},
            },
            fixes=[
                "Check the Spark UI for the slow stage and its largest tasks. A few keys likely "
                "hold most of the rows.",
                "Enable adaptive query execution skew join handling, or salt the hot keys.",
                "Filter out null or default keys before the join or aggregation.",
            ],
            category="data",
        )
    ]


def spill(ctx: Ctx) -> list[Suspect]:
    if not ctx.slower:
        return []
    evidence: dict[str, Any] = {}
    for name, label in (
        ("spark.disk_spill_bytes", "disk spill (Spark event log)"),
        ("queries.spill_bytes", "disk spill (SQL statements)"),
    ):
        m = ctx.get(name)
        if m is None or not (m.flagged and m.direction == "up") or m.target is None:
            continue
        if float(m.target) >= MIN_SPILL_BYTES:
            evidence[label] = {"before": m.baseline, "after": m.target}
    if not evidence:
        return []
    return [
        Suspect(
            rule="spill",
            title="Much more data spilled from memory to disk than usual",
            confidence=ctx.confidence(0.65),
            explained_share=None,
            evidence=evidence,
            fixes=[
                "Use a node type with more memory per core, or fewer cores per node.",
                "Raise spark.sql.shuffle.partitions so each task handles less data.",
                "Check for data growth or skew, which often causes the spill.",
            ],
            category="compute",
        )
    ]
