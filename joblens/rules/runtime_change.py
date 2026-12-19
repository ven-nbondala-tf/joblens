"""The Databricks Runtime or serverless environment version changed."""

from __future__ import annotations

from typing import Any

from ..models import Suspect
from .base import RUNTIME_SETTINGS, Ctx, split_task


def runtime_change(ctx: Ctx) -> list[Suspect]:
    if not ctx.slower:
        return []
    changed = ctx.flagged_settings(RUNTIME_SETTINGS)
    if not changed:
        return []
    rows: list[dict[str, Any]] = []
    tasks: set[str] = set()
    for m in changed:
        key, setting = split_task(m.name)
        tasks.add(key)
        rows.append(
            {"task": key, "setting": setting, "before": str(m.baseline), "after": str(m.target)}
        )
    first = rows[0]
    return [
        Suspect(
            rule="runtime_change",
            title=f"Runtime changed from {first['before']} to {first['after']}",
            confidence=ctx.confidence(0.6),
            explained_share=ctx.share_of_delta(tasks),
            evidence={"changes": rows},
            fixes=[
                "Pin the earlier runtime or environment version and compare a run.",
                "If the new version is slower on purpose, read its release notes for changed "
                "defaults, then adjust the affected settings.",
            ],
            category="runtime",
        )
    ]
