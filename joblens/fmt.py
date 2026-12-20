"""Small formatting helpers."""

from __future__ import annotations


def seconds(s: float | None) -> str:
    if s is None:
        return "n/a"
    s = float(s)
    if 0 < s < 0.5:
        return "under 1 s"
    if round(s) < 60:
        return f"{s:.0f} s"
    if round(s) < 600:
        # Under 10 minutes the seconds matter: "1 min 59 s", not "2 min" next to "76 s".
        m, sec = divmod(round(s), 60)
        return f"{m} min {sec} s" if sec else f"{m} min"
    if s < 5400:
        return f"{s / 60:.0f} min"
    return f"{s / 3600:.1f} h"


def _exact(s: float) -> str:
    m, sec = divmod(round(float(s)), 60)
    return f"{m} min {sec} s" if m else f"{sec} s"


def seconds_pair(a: float | None, b: float | None) -> tuple[str, str]:
    """Two durations for "from X to Y". If rounding would make them read the same, show seconds."""
    x, y = seconds(a), seconds(b)
    if a is not None and b is not None and x == y and round(a) != round(b):
        return _exact(a), _exact(b)
    return x, y


def pct(p: float | None, digits: int = 0) -> str:
    """'+57%'. From 1000 percent up, a multiple reads better: '46x' instead of '+4491%'."""
    if p is None:
        return "n/a"
    if p >= 1000:
        return f"{1 + p / 100:.0f}\u00d7"
    return f"{p:+.{digits}f}%"


def vs_usual(p: float | None) -> str:
    """'+57% vs the usual' or '46x the usual'."""
    if p is None:
        return ""
    text = pct(p)
    return f"{text} the usual" if text.endswith("\u00d7") else f"{text} vs the usual"


def size(b: float | None) -> str:
    if b is None:
        return "n/a"
    b = float(b)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(b) < 1024 or unit == "TiB":
            return f"{b:.0f} {unit}" if unit == "B" else f"{b:.1f} {unit}"
        b /= 1024
    return f"{b:.1f} TiB"


def metric_value(value: float | str | None, unit: str) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, str):
        return value
    if unit == "s":
        return seconds(value)
    if unit == "bytes":
        return size(value)
    return number(value)


def number(value: float | None, unit: str = "") -> str:
    """A count or a small quantity, with one decimal below 10 so 6.6 does not print as 7."""
    if value is None:
        return "n/a"
    v = float(value)
    text = f"{v:,.1f}" if 0 < abs(v) < 10 and v != int(v) else f"{v:,.0f}"
    return f"{text} {unit}".strip()


def short_sha(value: object) -> str:
    s = str(value or "")
    return s[:7] if len(s) >= 12 and all(c in "0123456789abcdef" for c in s.lower()) else s


def times(target: float | None, base: float | None) -> str:
    """'2.1x' for a slowdown, '' when it is not meaningful."""
    if not target or not base or base <= 0:
        return ""
    r = target / base
    return f"{r:.1f}\u00d7" if r >= 1.15 or r <= 0.87 else ""


def signed_seconds(delta: float | None) -> str:
    if delta is None:
        return "n/a"
    sign = "+" if delta >= 0 else "-"
    return f"{sign}{seconds(abs(delta))}"


def confidence_word(c: float) -> str:
    if c >= 0.75:
        return "High"
    if c >= 0.5:
        return "Medium"
    return "Low"


def share_phrase(share: float | None) -> str:
    """How much of the slowdown a cause accounts for, in words."""
    if share is None:
        return ""
    if share >= 0.9:
        return "nearly all of the slowdown"
    if share >= 0.6:
        return "most of the slowdown"
    if share >= 0.35:
        return "about half of the slowdown"
    return "part of the slowdown"


_JOB_METRICS = {
    "wall_s": "Run duration",
    "tasks_total_s": "Task time, all tasks",
    "exec_total_s": "Execution time",
    "queue_total_s": "Time in queue",
    "setup_total_s": "Cluster start-up time",
    "git.commit": "Git commit",
    "performance_target": "Serverless performance mode",
    "input.bytes": "Input size",
    "input.rows": "Input rows",
    "input.rows_written": "Rows written to inputs",
    "input.files": "Input files",
    "cost.node_hours": "Compute (node-hours)",
    "cost.estimated_usd": "Estimated cost (USD)",
    "cost.billed_usd": "Billed cost (USD, list price)",
    "cost.billed_dbus": "Billed DBUs",
    "queries.count": "SQL statements",
    "queries.total_s": "SQL time",
    "queries.compute_s": "SQL compute time",
    "queries.spill_bytes": "SQL spill to disk",
    "spark.skew_ratio": "Slowest task vs typical task",
    "spark.straggler_s": "Slowest task",
    "spark.disk_spill_bytes": "Spark spill to disk",
    "spark.memory_spill_bytes": "Spark spill (memory)",
    "cluster.nodes_lost": "Nodes lost",
    "cluster.spot_preemptions": "Spot preemptions",
    "cluster.failed_scaleups": "Failed scale-ups",
    "cluster.driver_restarts": "Driver restarts",
    "cluster.init_script_s": "Init script time",
}

_TASK_SETTINGS = {
    "duration_s": "duration",
    "queue_s": "time in queue",
    "setup_s": "start-up time",
    "compute_kind": "compute type",
    "node_type": "worker node type",
    "driver_node_type": "driver node type",
    "workers": "workers",
    "workers_observed": "observed workers",
    "photon": "Photon",
    "availability": "spot or on-demand",
    "spark_version": "runtime version",
    "environment_version": "environment version",
    "performance_target": "performance mode",
    "existing_cluster_id": "cluster",
    "warehouse_id": "SQL warehouse",
}


def metric_label(name: str) -> str:
    """'task.load.duration_s' -> 'load: duration'. Unknown names are returned unchanged."""
    if name in _JOB_METRICS:
        return _JOB_METRICS[name]
    if name.startswith("task."):
        key, _, setting = name[len("task.") :].rpartition(".")
        return f"{key}: {_TASK_SETTINGS.get(setting, setting.replace('_', ' '))}"
    if name.startswith("input.table."):
        table, _, what = name[len("input.table.") :].rpartition(".")
        label = _JOB_METRICS.get(f"input.{what}", what).lower()
        return f"{table}: {label}"
    return name


_ORDER = ("wall_s", "tasks_total_s", "exec_total_s", "queue_total_s", "setup_total_s")


def metric_order(name: str) -> tuple[int, str]:
    """Sort key for showing metrics: run timings, then tasks, then inputs, settings and cost."""
    if name in _ORDER:
        return (_ORDER.index(name), "")
    if name.startswith("task.") and name.endswith(".duration_s"):
        return (10, name)
    if name.startswith("input."):
        return (20, name)
    if name.startswith("task."):
        return (30, name)
    if name.startswith("cost."):
        return (50, name)
    return (40, name)


def plural(n: int, word: str) -> str:
    """'1 run', '3 runs'."""
    return f"{n} {word}" if n == 1 else f"{n} {word}s"
