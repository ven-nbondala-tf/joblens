"""Compare each statement of a run with the same statement in earlier runs."""

from __future__ import annotations

import statistics

from ..config import Config
from ..models import RunSnapshot, StatementDiff


def diff_statements(
    target: RunSnapshot, baselines: list[RunSnapshot], cfg: Config
) -> list[StatementDiff]:
    """Statements that regressed or are new, slowest first. Needs statements on the target."""
    if not target.statements or not baselines:
        return []
    with_data = [b for b in baselines if b.statements]
    if not with_data:
        return []
    out: list[StatementDiff] = []
    for fp, t in target.statements.items():
        seen = [b.statements[fp] for b in with_data if fp in b.statements]
        if not seen:
            out.append(
                StatementDiff(
                    fingerprint=fp,
                    status="new",
                    preview=t["preview"],
                    baseline_s=None,
                    target_s=t["total_s"],
                    detail={"count": t["count"], "compute_s": round(t["compute_s"], 1)},
                )
            )
            continue
        if len(seen) < max(2, len(with_data) // 2):
            continue  # too rarely seen to call a baseline
        med = statistics.median(a["total_s"] for a in seen)
        delta = t["total_s"] - med
        if delta >= cfg.min_abs_change_s and med > 0 and t["total_s"] / med > cfg.ratio_threshold:
            out.append(
                StatementDiff(
                    fingerprint=fp,
                    status="regressed",
                    preview=t["preview"],
                    baseline_s=med,
                    target_s=t["total_s"],
                    detail={
                        "count": t["count"],
                        "baseline_count": statistics.median(a["count"] for a in seen),
                        "compute_s": round(t["compute_s"], 1),
                        "baseline_compute_s": round(
                            statistics.median(a["compute_s"] for a in seen), 1
                        ),
                    },
                )
            )
    out.sort(key=lambda d: (d.target_s or 0.0) - (d.baseline_s or 0.0), reverse=True)
    return out
