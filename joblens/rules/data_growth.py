"""Input data grew roughly in proportion to runtime."""

from __future__ import annotations

from typing import Any

from ..models import Suspect
from .base import Ctx


def _slowed_parts(ctx: Ctx) -> list[tuple[str, float]]:
    """Parts of the run that got slower, with their percent change: steps, statements, tasks."""
    parts = [(f"step '{s.step}'", s.pct_change) for s in ctx.steps if s.pct_change]
    for st in ctx.statements:
        if st.status == "regressed" and st.baseline_s and st.target_s:
            parts.append(("a SQL statement", (st.target_s / st.baseline_s - 1) * 100))
    for m in ctx.metrics:
        if m.name.startswith("task.") and m.name.endswith(".duration_s"):
            if m.flagged and m.direction == "up" and m.pct_change:
                parts.append((f"task {m.name[5:-11]}", m.pct_change))
    return [(label, float(pct)) for label, pct in parts if pct and pct > 0]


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
    # A step, statement or task that slowed about as much as the input grew is the clearest sign:
    # the work that reads the data scaled with it, even if fixed time elsewhere hides it overall.
    matched = [(label, pct) for label, pct in _slowed_parts(ctx) if 0.7 <= pct / growth <= 1.4]
    part = max(matched, key=lambda x: x[1]) if matched else None
    # Fixed start-up time dilutes the runtime change, so runtime can rise by less than the input.
    if part is None and not 0.25 <= ratio <= 2.0:
        return []
    close = part is not None or 0.7 <= ratio <= 1.4
    conf = 0.92 if part else 0.8 if close else 0.6 if ratio >= 0.5 else 0.5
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
    if part:
        evidence["slowed_part"] = {"part": part[0], "pct_change": round(part[1], 1)}
    return [
        Suspect(
            rule="data_growth",
            title=(
                f"Input grew {growth:.0f}%, and {part[0]} slowed {part[1]:.0f}% with it"
                if part
                else f"Input grew {growth:.0f}%, close to the {p.pct_change:.0f}% runtime increase"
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
