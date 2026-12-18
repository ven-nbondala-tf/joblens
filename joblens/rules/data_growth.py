"""Input data grew roughly in proportion to runtime."""

from __future__ import annotations

from typing import Any

from ..models import Suspect
from .base import Ctx


def data_growth(ctx: Ctx) -> list[Suspect]:
    p = ctx.primary
    if not ctx.slower or p is None or p.pct_change is None:
        return []
    grown = [m for m in ctx.input_metrics() if m.flagged and m.direction == "up" and m.pct_change]
    if not grown:
        return []
    top = max(grown, key=lambda m: m.pct_change or 0.0)
    growth = float(top.pct_change or 0.0)
    ratio = p.pct_change / growth if growth else 0.0
    if not 0.5 <= ratio <= 2.0:
        return []
    conf = 0.8 if 0.7 <= ratio <= 1.4 else 0.6
    evidence: dict[str, Any] = {
        m.name: {
            "before": m.baseline,
            "after": m.target,
            "pct_change": round(m.pct_change or 0.0, 1),
        }
        for m in grown
    }
    evidence["runtime_pct_change"] = round(p.pct_change, 1)
    return [
        Suspect(
            rule="data_growth",
            title=f"Input grew {growth:.0f}%, close to the {p.pct_change:.0f}% runtime increase",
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
