"""Queue, setup or wait-for-compute time went up while execution time stayed flat."""

from __future__ import annotations

from ..models import Suspect
from .base import Ctx


def _delta(ctx: Ctx, name: str) -> float:
    m = ctx.get(name)
    if m is None or m.target is None or m.baseline is None:
        return 0.0
    return float(m.target) - float(m.baseline)


def queue_or_compute_wait(ctx: Ctx) -> list[Suspect]:
    total = ctx.total_delta_s
    if not ctx.slower or not total or total <= 0:
        return []
    wait = _delta(ctx, "queue_total_s") + _delta(ctx, "setup_total_s")
    if wait < max(ctx.cfg.min_abs_change_s, 1.0):
        return []
    exec_m = ctx.get("exec_total_s")
    exec_up = bool(exec_m and exec_m.flagged and exec_m.direction == "up")
    share = min(1.0, wait / total)
    if exec_up or share < 0.5:
        return []
    q, s = _delta(ctx, "queue_total_s"), _delta(ctx, "setup_total_s")
    return [
        Suspect(
            rule="queue_or_compute_wait",
            title="The run waited longer for compute; the code was not slower",
            confidence=ctx.confidence(0.8 if share >= 0.7 else 0.6),
            explained_share=share,
            evidence={
                "queue_added_s": round(q, 1),
                "setup_added_s": round(s, 1),
                "execution_change_pct": round(exec_m.pct_change or 0.0, 1) if exec_m else None,
            },
            fixes=[
                "This is capacity, not code. Check for cluster pool shortages or "
                "start-up delays at the time of the run.",
                "Use an instance pool, or stagger jobs that start at the same minute.",
                "Check workspace concurrency limits and the job's max concurrent runs.",
            ],
            category="capacity",
        )
    ]
