"""Nodes were lost, preempted or failed to start during the run."""

from __future__ import annotations

from typing import Any

from ..models import Suspect
from .base import Ctx

_LABEL = {
    "cluster.nodes_lost": "nodes lost",
    "cluster.spot_preemptions": "spot preemptions",
    "cluster.failed_scaleups": "failed scale-ups",
    "cluster.driver_restarts": "driver restarts",
}


def spot_instability(ctx: Ctx) -> list[Suspect]:
    if not ctx.slower:
        return []
    evidence: dict[str, Any] = {}
    worst = 0.0
    for name, label in _LABEL.items():
        m = ctx.get(name)
        if m is None or m.target is None or float(m.target) <= 0:
            continue
        base = float(m.baseline or 0.0)
        if float(m.target) > base:
            evidence[label] = {"before": base, "after": float(m.target)}
            worst = max(worst, float(m.target) - base)
    if not evidence:
        return []
    availability = [
        m
        for m in ctx.metrics
        if m.name.endswith(".availability") and str(m.target).upper().find("SPOT") >= 0
    ]
    if availability:
        evidence["availability"] = "spot instances in use"
    conf = 0.75 if "spot preemptions" in evidence or "nodes lost" in evidence else 0.55
    return [
        Suspect(
            rule="spot_instability",
            title="The cluster lost nodes or failed to scale during this run",
            confidence=ctx.confidence(conf),
            explained_share=None,
            evidence=evidence,
            fixes=[
                "Use on-demand instances for the driver and for jobs with a tight deadline.",
                "Set SPOT_WITH_FALLBACK so lost spot capacity is replaced by on-demand nodes.",
                "Check the cluster event log for the times of the losses.",
            ],
            category="compute",
        )
    ]
