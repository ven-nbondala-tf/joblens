"""Plain dataclasses shared by every part of joblens."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

from . import __version__


@dataclass
class TaskSnapshot:
    """One task of one run, reduced to the fields joblens compares."""

    task_key: str
    run_id: int | None = None
    task_type: str = "unknown"
    source_path: str | None = None
    life_cycle_state: str | None = None
    result_state: str | None = None
    start_ms: int | None = None
    end_ms: int | None = None
    duration_s: float | None = None  # setup + execution + cleanup, falls back to run_duration
    queue_s: float = 0.0
    setup_s: float = 0.0
    compute_kind: str = "unknown"  # classic | serverless | warehouse | unknown
    compute: dict[str, str] = field(default_factory=dict)
    cluster_id: str | None = None
    attempt: int = 0
    params: dict[str, str] = field(default_factory=dict)
    completed: bool = False


@dataclass
class RunSnapshot:
    """One job run, reduced to the fields joblens compares."""

    run_id: int
    job_id: int | None = None
    job_name: str = ""
    life_cycle_state: str | None = None
    result_state: str | None = None
    in_progress: bool = False
    start_ms: int | None = None
    end_ms: int | None = None
    wall_s: float | None = None
    queue_s: float = 0.0
    setup_s: float = 0.0
    tasks: list[TaskSnapshot] = field(default_factory=list)
    git_commit: str | None = None
    git_url: str | None = None
    git_branch: str | None = None
    job_params: dict[str, str] = field(default_factory=dict)
    performance_target: str | None = None
    run_page_url: str | None = None
    # Numbers and labels added by optional collectors (tables, queries, ...).
    extras: dict[str, float] = field(default_factory=dict)
    attrs: dict[str, str] = field(default_factory=dict)

    def task(self, key: str) -> TaskSnapshot | None:
        for t in self.tasks:
            if t.task_key == key:
                return t
        return None


@dataclass
class MetricDiff:
    """One metric, target versus the baseline."""

    name: str
    scope: str  # job | task:<key> | input
    kind: str  # numeric | categorical
    unit: str = ""
    baseline: float | str | None = None  # median (numeric) or most common value (categorical)
    baseline_mad: float | None = None
    target: float | str | None = None
    pct_change: float | None = None
    robust_z: float | None = None
    flagged: bool = False
    direction: str = ""  # up | down | changed | ""


@dataclass
class StatementDiff:
    fingerprint: str
    status: str  # regressed | new | removed
    preview: str = ""
    baseline_s: float | None = None
    target_s: float | None = None
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass
class StepDiff:
    step: str
    baseline_s: float | None = None
    target_s: float | None = None
    pct_change: float | None = None


@dataclass
class CostInfo:
    kind: str = "none"  # exact | estimated | relative | none
    label: str = "Cost not available"
    value: float | None = None
    baseline_value: float | None = None
    pct_change: float | None = None
    unit: str = ""


@dataclass
class Suspect:
    rule: str
    title: str
    confidence: float
    explained_share: float | None
    evidence: dict[str, Any]
    fixes: list[str]
    category: str

    @property
    def score(self) -> float:
        share = 0.5 if self.explained_share is None else self.explained_share
        return self.confidence * share


@dataclass
class Report:
    job_id: int
    job_name: str
    run_id: int
    mode: str  # adhoc | in_job | sweep | cli
    compute_type: str  # classic | serverless | mixed | unknown
    status: str  # regressed | normal | improved | insufficient_history
    headline: str
    summary: str
    suspects: list[Suspect] = field(default_factory=list)
    metrics: list[MetricDiff] = field(default_factory=list)
    statements: list[StatementDiff] = field(default_factory=list)
    steps: list[StepDiff] = field(default_factory=list)
    cost: CostInfo = field(default_factory=CostInfo)
    baseline_run_ids: list[int] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    generated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    joblens_version: str = __version__
    run_page_url: str | None = None
    duration_s: float | None = None
    baseline_median_duration_s: float | None = None
    duration_change_pct: float | None = None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["generated_at"] = self.generated_at.isoformat()
        return d

    def to_json(self, indent: int | None = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, default=str)

    def show(self) -> None:
        from .report.render_text import render_text

        print(render_text(self))
