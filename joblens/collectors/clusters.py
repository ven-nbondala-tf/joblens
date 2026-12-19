"""Cluster events for the job clusters a classic run used (Tier 0).

Counts node losses, preemptions, failed scale-ups and driver restarts, adds up init script time,
and works out the average worker count observed while each task ran. Serverless tasks have no
cluster and are skipped.
"""

from __future__ import annotations

import re
from typing import Any

from ..models import RunSnapshot, TaskSnapshot
from ..session import Session

MAX_EVENTS = 2000
PAD_BEFORE_MS = 5 * 60 * 1000  # a job cluster is created before its first task starts

EVENT_NAMES = [
    "NODES_LOST",
    "DECOMMISSION_STARTED",
    "RESIZING",
    "UPSIZE_COMPLETED",
    "ADD_NODES_FAILED",
    "AUTOSCALING_FAILED",
    "AUTOSCALING_BACKOFF",
    "DRIVER_NOT_RESPONDING",
    "RESTARTING",
    "INIT_SCRIPTS_STARTED",
    "INIT_SCRIPTS_FINISHED",
]
_SPOT = re.compile(r"spot|preempt|reclaim|instance[_ ]?termination", re.I)
COUNTERS = ("nodes_lost", "spot_preemptions", "failed_scaleups", "driver_restarts", "resizes")


def _name(t: Any) -> str:
    return str(getattr(getattr(t, "type", None), "value", getattr(t, "type", "")) or "")


def _reason_text(e: Any) -> str:
    r = getattr(getattr(e, "details", None), "reason", None)
    parts = [getattr(getattr(r, "code", None), "value", None), getattr(r, "type", None)]
    params = getattr(r, "parameters", None)
    if isinstance(params, dict):
        parts += [str(v) for v in params.values()]
    return " ".join(str(p) for p in parts if p)


def summarize_events(events: list[Any]) -> tuple[dict[str, float], list[tuple[int, int]]]:
    """Counters, and (timestamp_ms, workers) steps from resize events."""
    c = dict.fromkeys(COUNTERS, 0.0)
    init_s = 0.0
    init_start: int | None = None
    steps: list[tuple[int, int]] = []
    for e in sorted(events, key=lambda x: getattr(x, "timestamp", 0) or 0):
        n, ts = _name(e), int(getattr(e, "timestamp", 0) or 0)
        d = getattr(e, "details", None)
        if n == "NODES_LOST":
            c["nodes_lost"] += 1
            if _SPOT.search(_reason_text(e)):
                c["spot_preemptions"] += 1
        elif n == "DECOMMISSION_STARTED":
            c["spot_preemptions"] += 1
        elif n in ("ADD_NODES_FAILED", "AUTOSCALING_FAILED", "AUTOSCALING_BACKOFF"):
            c["failed_scaleups"] += 1
        elif n in ("DRIVER_NOT_RESPONDING", "RESTARTING"):
            c["driver_restarts"] += 1
        elif n == "RESIZING":
            c["resizes"] += 1
            tgt = getattr(d, "target_num_workers", None)
            if tgt is not None:
                steps.append((ts, int(tgt)))
        elif n == "UPSIZE_COMPLETED":
            cur = getattr(d, "current_num_workers", None)
            if cur is not None:
                steps.append((ts, int(cur)))
        elif n == "INIT_SCRIPTS_STARTED":
            init_start = ts
        elif n == "INIT_SCRIPTS_FINISHED" and init_start is not None:
            init_s += max(ts - init_start, 0) / 1000.0
            init_start = None
    c["init_script_s"] = init_s
    return c, steps


def initial_workers(t: TaskSnapshot) -> float | None:
    w = t.compute.get("workers", "")
    nums = [int(n) for n in re.findall(r"\d+", w)]
    if not nums:
        return None
    return float(nums[0])  # fixed N, or the autoscale minimum


def avg_workers(t: TaskSnapshot, steps: list[tuple[int, int]]) -> float | None:
    """Time-weighted worker count while the task ran, from the resize events."""
    start = t.start_ms
    end = t.end_ms or (t.start_ms + int((t.duration_s or 0) * 1000) if t.start_ms else None)
    cur = initial_workers(t)
    if start is None or end is None or end <= start or cur is None:
        return None
    before = [w for ts, w in steps if ts <= start]
    if before:
        cur = float(before[-1])
    total, last = 0.0, start
    for ts, w in steps:
        if ts <= start or ts >= end:
            continue
        total += cur * (ts - last)
        cur, last = float(w), ts
    total += cur * (end - last)
    return total / (end - start)


def _fetch(s: Session, cluster_id: str, start: int, end: int) -> list[Any]:
    from databricks.sdk.service.compute import EventType

    types = [EventType(n) for n in EVENT_NAMES if n in EventType.__members__]
    out: list[Any] = []
    for ev in s.w.clusters.events(
        cluster_id=cluster_id, start_time=start, end_time=end, event_types=types
    ):
        out.append(ev)
        if len(out) >= MAX_EVENTS:
            break
    return out


def enrich_clusters(s: Session, snap: RunSnapshot) -> list[str]:
    """Add cluster.* counters and task.<key>.workers_observed to a classic run."""
    limits: list[str] = []
    by_cluster: dict[str, list[TaskSnapshot]] = {}
    for t in snap.tasks:
        if t.compute_kind == "classic" and t.cluster_id and t.start_ms:
            by_cluster.setdefault(t.cluster_id, []).append(t)
    if not by_cluster:
        return limits
    totals = dict.fromkeys((*COUNTERS, "init_script_s"), 0.0)
    for cid, tasks in by_cluster.items():
        start = min(t.start_ms or 0 for t in tasks) - PAD_BEFORE_MS
        ends = [t.end_ms or t.start_ms or 0 for t in tasks]
        end = max(ends) or (snap.end_ms or start)
        try:
            events = _fetch(s, cid, start, end)
        except Exception as e:  # noqa: BLE001
            limits.append(f"Could not read cluster events ({type(e).__name__}).")
            continue
        counters, steps = summarize_events(events)
        for k, v in counters.items():
            totals[k] += v
        for t in tasks:
            wk = avg_workers(t, steps)
            if wk is not None:
                snap.extras[f"task.{t.task_key}.workers_observed"] = round(wk, 2)
    for k, v in totals.items():
        snap.extras[f"cluster.{k}"] = v
    return limits
