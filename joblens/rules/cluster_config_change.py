"""Node type, worker count, autoscale, Photon or spot settings changed."""

from __future__ import annotations

import re
from typing import Any

from ..models import MetricDiff, Suspect
from .base import COMPUTE_SETTINGS, Ctx, split_task

_LABEL = {
    "node_type": "worker node type",
    "driver_node_type": "driver node type",
    "workers": "worker count",
    "photon": "Photon",
    "availability": "instance availability (spot or on-demand)",
}


def _workers_max(text: str) -> int | None:
    nums = [int(n) for n in re.findall(r"\d+", text)]
    return max(nums) if nums else None


def _is_reduction(setting: str, before: str, after: str) -> bool:
    if setting == "workers":
        b, a = _workers_max(before), _workers_max(after)
        return b is not None and a is not None and a < b
    if setting == "photon":
        return before == "true" and after == "false"
    if setting == "availability":
        return "SPOT" in after.upper() and "SPOT" not in before.upper()
    return False


def cluster_config_change(ctx: Ctx) -> list[Suspect]:
    if not ctx.slower:
        return []
    changed: list[MetricDiff] = ctx.flagged_settings(COMPUTE_SETTINGS)
    if not changed:
        return []
    rows: list[dict[str, Any]] = []
    tasks: set[str] = set()
    reduced = False
    for m in changed:
        key, setting = split_task(m.name)
        before, after = str(m.baseline), str(m.target)
        tasks.add(key)
        r = _is_reduction(setting, before, after)
        reduced = reduced or r
        rows.append(
            {
                "task": key,
                "setting": _LABEL.get(setting, setting),
                "before": before,
                "after": after,
                "reduces_capacity": r,
            }
        )
    conf = 0.85 if reduced else 0.7
    first = rows[0]
    return [
        Suspect(
            rule="cluster_config_change",
            title=f"Compute changed: {first['setting']} went from {first['before']} "
            f"to {first['after']}",
            confidence=ctx.confidence(conf),
            explained_share=ctx.share_of_delta(tasks),
            evidence={"changes": rows},
            fixes=[
                "Revert the cluster setting to the earlier value and compare a run.",
                "Or right-size on purpose: pick the node type and worker count from the "
                "cluster's utilization, not from a default.",
            ],
            category="compute",
        )
    ]
