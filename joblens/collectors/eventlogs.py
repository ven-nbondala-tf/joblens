"""Spark event logs from cluster log delivery (opt-in: the cluster must deliver logs).

Reads the task end events and measures, per stage, how much slower the slowest task was than the
typical one (skew) and how many bytes were spilled to disk. Only Volumes and DBFS destinations
are read. Logs can be large, so reading stops at a size cap and the report says so.
"""

from __future__ import annotations

import gzip
import io
import json
import statistics
from collections.abc import Iterable, Iterator
from typing import Any

from ..models import RunSnapshot, TaskSnapshot
from ..session import Session

MAX_BYTES = 200 * 1024 * 1024  # compressed bytes read per cluster
MIN_STAGE_TASKS = 8
MIN_MEDIAN_MS = 500.0
MAX_DEPTH = 4
MAX_DECOMPRESSED = 1024**3  # bytes of log text read per cluster, after decompression
MAX_LINE = 1024**2  # a longer line is skipped, never held in memory


def parse_event_log(
    lines: Iterable[str], window: tuple[int, int] | None = None
) -> dict[str, float]:
    """Skew and spill numbers from Spark event log lines. Tasks outside ``window`` (ms) are skipped.

    Returns spark.skew_ratio and spark.straggler_s for the stage where the slowest task lost the
    most time against its stage median, plus total spill. Empty if no task events were found.
    """
    stages: dict[int, list[float]] = {}
    mem = disk = 0.0
    seen = 0
    for line in lines:
        if '"SparkListenerTaskEnd"' not in line:
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        info, m = ev.get("Task Info") or {}, ev.get("Task Metrics") or {}
        launch, finish = info.get("Launch Time"), info.get("Finish Time")
        if not launch or not finish or info.get("Failed") or info.get("Killed"):
            continue
        if window and not (window[0] <= launch <= window[1]):
            continue
        seen += 1
        stages.setdefault(int(ev.get("Stage ID", -1)), []).append(float(finish - launch))
        mem += float(m.get("Memory Bytes Spilled") or 0)
        disk += float(m.get("Disk Bytes Spilled") or 0)
    if not seen:
        return {}
    out = {"spark.memory_spill_bytes": mem, "spark.disk_spill_bytes": disk}
    best: tuple[float, float] | None = None  # (lost ms, ratio)
    for durs in stages.values():
        if len(durs) < MIN_STAGE_TASKS:
            continue
        med = statistics.median(durs)
        if med < MIN_MEDIAN_MS:
            continue
        lost = max(durs) - med
        if best is None or lost > best[0]:
            best = (lost, max(durs) / med)
    if best is not None:
        out["spark.skew_ratio"] = round(best[1], 2)
        out["spark.straggler_s"] = round(best[0] / 1000.0, 1)
    return out


# ---------------------------------------------------------------- reading the files


class _Source:
    """List and open files on a Volumes or DBFS path through the SDK."""

    def __init__(self, w: Any, root: str) -> None:
        self.w, self.volumes = w, root.startswith("/Volumes")

    def ls(self, path: str) -> list[tuple[str, bool, int]]:
        if self.volumes:
            return [
                (str(e.path), bool(e.is_directory), int(e.file_size or 0))
                for e in self.w.files.list_directory_contents(path)
            ]
        return [
            (str(f.path), bool(f.is_dir), int(f.file_size or 0)) for f in self.w.dbfs.list(path)
        ]

    def open(self, path: str) -> Any:
        if self.volumes:
            return self.w.files.download(path).contents
        return self.w.dbfs.open(path, read=True)


def _find(src: _Source, path: str, depth: int = 0) -> Iterator[tuple[str, int]]:
    if depth > MAX_DEPTH:
        return
    try:
        entries = src.ls(path)
    except Exception:  # noqa: BLE001 - a missing directory just means no logs
        return
    for p, is_dir, size in entries:
        if is_dir:
            yield from _find(src, p, depth + 1)
        elif p.rsplit("/", 1)[-1].startswith("eventlog"):
            yield p, size


class _Budget:
    def __init__(self, total: int) -> None:
        self.left, self.exhausted, self.skipped = total, False, 0


def _lines(stream: Any, path: str, budget: _Budget) -> Iterator[str]:
    """Decoded lines. Counts decompressed bytes, skips oversized lines, stops at the budget."""
    raw: Any = gzip.GzipFile(fileobj=stream) if path.endswith(".gz") else stream
    reader = io.BufferedReader(raw)
    while True:
        line = reader.readline(MAX_LINE + 1)
        if not line:
            return
        budget.left -= len(line)
        if budget.left < 0:
            budget.exhausted = True
            return
        if len(line) > MAX_LINE and not line.endswith(b"\n"):
            budget.skipped += 1
            while True:  # drain the rest of the oversized line without keeping it
                rest = reader.readline(MAX_LINE)
                budget.left -= len(rest)
                if budget.left < 0:
                    budget.exhausted = True
                    return
                if not rest or rest.endswith(b"\n"):
                    break
            continue
        yield line.decode("utf-8", errors="replace")


def read_cluster_log(
    w: Any, dest: str, cluster_id: str, window: tuple[int, int] | None
) -> tuple[dict[str, float], list[str]]:
    src = _Source(w, dest)
    root = f"{dest.rstrip('/')}/{cluster_id}/eventlog"
    files = sorted(_find(src, root))
    if not files:
        return {}, [f"No Spark event log found under {root}."]
    limits: list[str] = []
    used = 0
    budget = _Budget(MAX_DECOMPRESSED)

    def chained() -> Iterator[str]:
        nonlocal used
        for path, size in files:
            if used + size > MAX_BYTES:
                limits.append(
                    "Spark event logs are larger than the read limit, so skew and spill cover "
                    "only part of the run."
                )
                return
            used += size
            with src.open(path) as f:
                yield from _lines(f, path, budget)
                if budget.exhausted:
                    return

    total = parse_event_log(chained(), window)
    if budget.exhausted:
        limits.append(
            "Spark event logs are larger than the read limit once decompressed, so skew and "
            "spill cover only part of the run."
        )
    return total, limits


def enrich_eventlogs(s: Session, snap: RunSnapshot) -> list[str]:
    """Add spark.skew_ratio, spark.straggler_s and spark.*_spill_bytes for classic tasks."""
    by_cluster: dict[str, list[TaskSnapshot]] = {}
    for t in snap.tasks:
        if t.compute_kind == "classic" and t.cluster_id and t.log_dest and t.start_ms:
            by_cluster.setdefault(t.cluster_id, []).append(t)
    if not by_cluster:
        return []
    limits: list[str] = []
    agg: dict[str, float] = {}
    for cid, tasks in by_cluster.items():
        window = (
            min(t.start_ms or 0 for t in tasks) - 60_000,
            max(t.end_ms or t.start_ms or 0 for t in tasks) + 60_000,
        )
        try:
            nums, lim = read_cluster_log(s.w, tasks[0].log_dest or "", cid, window)
        except Exception as e:  # noqa: BLE001
            limits.append(f"Could not read Spark event logs ({type(e).__name__}).")
            continue
        limits += lim
        for k, v in nums.items():
            if k in ("spark.skew_ratio", "spark.straggler_s"):
                agg[k] = max(agg.get(k, 0.0), v)
            else:
                agg[k] = agg.get(k, 0.0) + v
    snap.extras.update(agg)
    return limits
