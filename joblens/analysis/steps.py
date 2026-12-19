"""Compare each tracked step with the same step in earlier runs."""

from __future__ import annotations

import statistics

from ..config import Config
from ..models import RunSnapshot, StepDiff


def diff_steps(target: RunSnapshot, baselines: list[RunSnapshot], cfg: Config) -> list[StepDiff]:
    """Steps that got clearly slower, biggest added time first."""
    with_data = [b for b in baselines if b.steps]
    if not target.steps or not with_data:
        return []
    out: list[StepDiff] = []
    for step, secs in target.steps.items():
        seen = [b.steps[step] for b in with_data if step in b.steps]
        if len(seen) < max(2, len(with_data) // 2):
            continue
        med = statistics.median(seen)
        if med > 0 and secs - med >= cfg.min_abs_change_s and secs / med > cfg.ratio_threshold:
            out.append(
                StepDiff(
                    step=step, baseline_s=med, target_s=secs, pct_change=(secs - med) / med * 100
                )
            )
    out.sort(key=lambda d: (d.target_s or 0.0) - (d.baseline_s or 0.0), reverse=True)
    return out
