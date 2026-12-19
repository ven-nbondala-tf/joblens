"""A step you timed with joblens.track() got slower."""

from __future__ import annotations

from .. import fmt
from ..models import Suspect
from .base import Ctx


def step_regression(ctx: Ctx) -> list[Suspect]:
    if not ctx.slower or not ctx.steps:
        return []
    added = sum((d.target_s or 0.0) - (d.baseline_s or 0.0) for d in ctx.steps)
    total = ctx.total_delta_s
    share = max(0.0, min(1.0, added / total)) if total and total > 0 else None
    top = ctx.steps[0]
    return [
        Suspect(
            rule="step_regression",
            title=(
                f"Step '{top.step}' went from {fmt.seconds(top.baseline_s)} to "
                f"{fmt.seconds(top.target_s)}"
            ),
            confidence=ctx.confidence(0.9 if share and share >= 0.5 else 0.75),
            explained_share=share,
            evidence={
                "steps": [
                    {"step": d.step, "before_s": d.baseline_s, "after_s": d.target_s}
                    for d in ctx.steps[:5]
                ],
                "seconds_added": round(added, 1),
            },
            fixes=[
                f"Start with the code inside the '{top.step}' step. It took "
                f"{fmt.seconds((top.target_s or 0) - (top.baseline_s or 0))} longer.",
                "Check the data that step reads, and what changed in it since the earlier runs.",
            ],
            category="code",
        )
    ]
