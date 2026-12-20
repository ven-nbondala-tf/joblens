"""Statement-level and performance-mode rules (need query history)."""

from __future__ import annotations

from typing import Any

from .. import fmt
from ..models import StatementDiff, Suspect
from .base import Ctx


def _evidence(rows: list[StatementDiff]) -> list[dict[str, Any]]:
    return [
        {
            "fingerprint": d.fingerprint,
            "statement": d.preview,
            "before_s": d.baseline_s,
            "after_s": d.target_s,
        }
        for d in rows[:3]
    ]


def _share(ctx: Ctx, added_s: float) -> float | None:
    total = ctx.total_delta_s
    if not total or total <= 0:
        return None
    return max(0.0, min(1.0, added_s / total))


def statement_regression(ctx: Ctx) -> list[Suspect]:
    rows = [d for d in ctx.statements if d.status == "regressed"]
    if not ctx.slower or not rows:
        return []
    added = sum((d.target_s or 0.0) - (d.baseline_s or 0.0) for d in rows)
    top = rows[0]
    before, after = fmt.seconds_pair(top.baseline_s, top.target_s)
    share = _share(ctx, added)
    return [
        Suspect(
            rule="statement_regression",
            title=(
                f"A SQL statement went from {before} to {after}"
                if len(rows) == 1
                else f"{len(rows)} SQL statements got slower; the worst went from "
                f"{before} to {after}"
            ),
            confidence=ctx.confidence(0.8 if share and share >= 0.5 else 0.65),
            explained_share=share,
            evidence={"statements": _evidence(rows), "seconds_added": round(added, 1)},
            fixes=[
                "Open the slowest statement in query history and compare its query profile "
                "with an earlier run.",
                "Check the tables it reads for more files or a changed layout (OPTIMIZE, "
                "clustering).",
                "Look for a changed join order or a missing filter after a code change.",
            ],
            category="sql",
        )
    ]


def new_statement(ctx: Ctx) -> list[Suspect]:
    rows = [d for d in ctx.statements if d.status == "new"]
    if not ctx.slower or not rows:
        return []
    added = sum(d.target_s or 0.0 for d in rows)
    if added < ctx.cfg.min_abs_change_s:
        return []
    share = _share(ctx, added)
    if share is not None and share < 0.1:
        return []
    return [
        Suspect(
            rule="new_statement",
            title=(
                f"A new SQL statement added {fmt.seconds(added)}"
                if len(rows) == 1
                else f"{len(rows)} new SQL statements added {fmt.seconds(added)}"
            ),
            confidence=ctx.confidence(0.7 if share and share >= 0.4 else 0.5),
            explained_share=share,
            evidence={"statements": _evidence(rows), "seconds_added": round(added, 1)},
            fixes=[
                "Check whether the new statement is intended. A recent code change often adds one.",
                "If it is, review its cost on its own: filters, joins and the size of its inputs.",
            ],
            category="sql",
        )
    ]


def performance_mode_change(ctx: Ctx) -> list[Suspect]:
    m = ctx.get("performance_target")
    if not ctx.slower or m is None or not m.flagged:
        return []
    before, after = str(m.baseline), str(m.target)
    standard_now = (
        "PERFORMANCE_OPTIMIZED" in before.upper() and "PERFORMANCE_OPTIMIZED" not in after.upper()
    )
    return [
        Suspect(
            rule="performance_mode_change",
            title=f"Serverless performance mode changed from {before} to {after}",
            confidence=ctx.confidence(0.75 if standard_now else 0.5),
            explained_share=ctx.share_of_delta(None) if standard_now else None,
            evidence={"before": before, "after": after, "switched_to_standard": standard_now},
            fixes=[
                "Standard mode trades start-up time for lower cost. Switch the job back to "
                "performance optimized if its start-up time matters.",
                "Or keep standard on purpose and accept the longer start-up.",
            ],
            category="compute",
        )
    ]
