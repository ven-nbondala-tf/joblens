"""Shared context and helpers for rules."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from ..config import Config
from ..models import MetricDiff, RunSnapshot, StatementDiff, StepDiff, Suspect

COMPUTE_SETTINGS = ("node_type", "driver_node_type", "workers", "photon", "availability")
RUNTIME_SETTINGS = ("spark_version", "environment_version")


@dataclass
class Ctx:
    target: RunSnapshot
    baselines: list[RunSnapshot]
    metrics: list[MetricDiff]
    cfg: Config
    mode: str = "adhoc"
    low_history: bool = False
    statements: list[StatementDiff] = field(default_factory=list)
    steps: list[StepDiff] = field(default_factory=list)
    _by_name: dict[str, MetricDiff] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        self._by_name = {m.name: m for m in self.metrics}

    def get(self, name: str) -> MetricDiff | None:
        return self._by_name.get(name)

    @property
    def primary(self) -> MetricDiff | None:
        """The run-level duration metric the report is about."""
        if self.mode == "in_job":
            return self.get("tasks_total_s") or self.get("wall_s")
        return self.get("wall_s") or self.get("tasks_total_s")

    @property
    def total_delta_s(self) -> float | None:
        p = self.primary
        if p is None or p.target is None or p.baseline is None:
            return None
        return float(p.target) - float(p.baseline)

    @property
    def slower(self) -> bool:
        p = self.primary
        if p is None or p.pct_change is None or p.pct_change <= 0:
            return False
        warn = self.cfg.warn_if_slower_pct
        return p.flagged or (warn is not None and p.pct_change >= warn)

    def task_deltas(self, only_flagged: bool = True) -> dict[str, float]:
        """Task key -> seconds added versus the baseline median (positive = slower)."""
        out: dict[str, float] = {}
        for m in self.metrics:
            if (
                m.kind != "numeric"
                or not m.name.startswith("task.")
                or not m.name.endswith(".duration_s")
            ):
                continue
            if only_flagged and not (m.flagged and m.direction == "up"):
                continue
            key = m.name[len("task.") : -len(".duration_s")]
            out[key] = float(m.target or 0.0) - float(m.baseline or 0.0)
        return out

    def share_of_delta(self, task_keys: set[str] | None = None) -> float | None:
        """Fraction of the total slowdown that the given tasks account for."""
        total = self.total_delta_s
        if not total or total <= 0:
            return None
        deltas = self.task_deltas(only_flagged=False)
        picked = sum(
            d for k, d in deltas.items() if (task_keys is None or k in task_keys) and d > 0
        )
        return max(0.0, min(1.0, picked / total))

    def flagged_settings(self, settings: tuple[str, ...]) -> list[MetricDiff]:
        out = []
        for m in self.metrics:
            if not (m.kind == "categorical" and m.flagged and m.name.startswith("task.")):
                continue
            if m.name.rsplit(".", 1)[-1] in settings:
                out.append(m)
        return out

    def input_metrics(self) -> list[MetricDiff]:
        return [m for m in self.metrics if m.scope == "input" and m.kind == "numeric"]

    def confidence(self, base: float) -> float:
        """Cap confidence when the baseline is thin."""
        return round(base * (0.6 if self.low_history else 1.0), 2)


Rule = Callable[[Ctx], list[Suspect]]


def split_task(name: str) -> tuple[str, str]:
    """'task.load.node_type' -> ('load', 'node_type')."""
    body = name[len("task.") :]
    key, _, setting = body.rpartition(".")
    return key, setting
