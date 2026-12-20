"""Input data grew roughly in proportion to runtime."""

from __future__ import annotations

from typing import Any

from ..models import Suspect
from .base import Ctx


def data_growth(ctx: Ctx) -> list[Suspect]:
    p = ctx.primary
    if not ctx.slower or p is None or p.pct_change is None:
        return []
    # File counts are the small_files rule's business: more files is not more data.
    grown = [
        m
        for m in ctx.input_metrics()
        if m.flagged and m.direction == "up" and m.pct_change and not m.name.endswith(".files")
    ]
    if not grown:
        return []
    top = max(grown, key=lambda m: m.pct_change or 0.0)
    growth = float(top.pct_change or 0.0)
    ratio = p.pct_change / growth if growth else 0.0
    # Fixed start-up time dilutes the runtime change, so runtime can rise by less than the input.
    if not 0.25 <= ratio <= 2.0:
        return []
    close = 0.7 <= ratio <= 1.4
    conf = 0.8 if close else 0.6 if ratio >= 0.5 else 0.5
    evidence: dict[str, Any] = {
        m.name: {
            "before": m.baseline,
            "after": m.target,
            "pct_change": round(m.pct_change or 0.0, 1),
        }
        for m in grown
    }
    evidence["runtime_pct_change"] = round(p.pct_change, 1)
    evidence["in_proportion"] = close
    return [
        Suspect(
            rule="data_growth",
            title=(
                f"Input grew {growth:.0f}%, close to the {p.pct_change:.0f}% runtime increase"
                if close
                else f"Input grew {growth:.0f}%, while the runtime rose {p.pct_change:.0f}%"
            ),
            confidence=ctx.confidence(conf),
            explained_share=min(1.0, growth / p.pct_change),
            evidence=evidence,
            fixes=[
                "This is expected growth, not a regression. Plan compute for the larger input.",
                "Process only new data (incremental processing) instead of re-reading everything.",
                "Filter on partition or clustering columns so the job reads less.",
            ],
            category="data",
        )
    ]
