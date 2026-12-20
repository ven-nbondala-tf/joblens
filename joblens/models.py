"""Plain dataclasses shared by every part of joblens."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

from . import __version__

log = logging.getLogger("joblens")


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
    log_dest: str | None = None  # cluster log delivery destination, if configured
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
    # fingerprint -> {count, total_s, compute_s, read_bytes, failed, preview} (query history)
    statements: dict[str, dict[str, Any]] = field(default_factory=dict)
    # step name -> seconds, written by joblens.track
    steps: dict[str, float] = field(default_factory=dict)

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
    label: str = "Not available for this run. Set billing_view to see billed cost."
    value: float | None = None
    baseline_value: float | None = None
    pct_change: float | None = None
    unit: str = ""
    # False when the number covers only a small part of the run (for example SQL compute in a
    # run that is mostly Python), so it is not shown next to the run's duration.
    representative: bool = True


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
    narration: str = "template"  # template | llm (numbers verified against the analysis)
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

    # ------------------------------------------------------------------ outputs

    def show(self, html: bool = True, all_metrics: bool = False) -> None:
        """Show the report: an HTML card in a Databricks notebook, plain text elsewhere."""
        if html:
            from .context import display_html
            from .report.render_html import render_html

            try:
                if display_html(render_html(self, all_metrics)):
                    return
            except Exception:  # noqa: BLE001 - fall through to text
                pass
        from .report.render_text import render_text

        print(render_text(self, all_metrics))

    def to_html(self, all_metrics: bool = False) -> str:
        from .report.render_html import render_html

        return render_html(self, all_metrics)

    def to_text(self, all_metrics: bool = False) -> str:
        from .report.render_text import render_text

        return render_text(self, all_metrics)

    def to_markdown(self, flavor: str = "github") -> str:
        from .report.render_markdown import render_markdown

        return render_markdown(self, flavor)

    def _guard(self, what: str, fn: Callable[[], bool]) -> bool:
        """In in_job mode an output failure is logged and swallowed. Elsewhere it raises."""
        try:
            return fn()
        except Exception as e:
            if self.mode != "in_job":
                raise
            msg = f"{what} failed: {type(e).__name__}"
            log.warning("joblens %s", msg)
            self.limitations.append(msg)
            return False

    def save(self, table: str | None = None, spark: Any | None = None) -> bool:
        """Append this report to a Delta table (default: the configured history table)."""
        from .config import get_config
        from .report.save import save_report

        name = table or get_config().history_table

        def run() -> bool:
            save_report(self, name, spark)
            return True

        return self._guard("Saving the report", run)

    def notify(
        self,
        slack_webhook: str | None = None,
        webhook_url: str | None = None,
        only_if_regressed: bool = True,
    ) -> bool:
        """Post to a Slack incoming webhook and/or a generic webhook."""
        from .config import get_config
        from .report.notify import send

        slack = slack_webhook or get_config().slack_webhook

        def run() -> bool:
            return send(
                self,
                slack_webhook=slack,
                webhook_url=webhook_url,
                only_if_regressed=only_if_regressed,
            )

        return self._guard("Sending the notification", run)

    def raise_if_slower(self, pct: float) -> None:
        """Opt-in failure: raise SlowerThanThreshold if the run is at least `pct` percent slower."""
        from .errors import SlowerThanThreshold

        if self.duration_change_pct is not None and self.duration_change_pct >= pct:
            raise SlowerThanThreshold(
                f"Run {self.run_id} is {self.duration_change_pct:.0f}% slower than usual "
                f"(limit {pct:.0f}%)."
            )
