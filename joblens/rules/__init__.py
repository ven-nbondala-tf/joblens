"""Rule registry. Each rule is a function Ctx -> list[Suspect]."""

from __future__ import annotations

import logging

from ..models import Suspect
from .base import Ctx, Rule
from .cluster_config_change import cluster_config_change
from .code_change import code_change
from .data_growth import data_growth
from .queue_or_compute_wait import queue_or_compute_wait
from .runtime_change import runtime_change
from .small_files import small_files
from .spark import data_skew, spill
from .spot_instability import spot_instability
from .statements import new_statement, performance_mode_change, statement_regression
from .step_regression import step_regression

log = logging.getLogger("joblens")

RULES: list[Rule] = [
    code_change,
    data_growth,
    cluster_config_change,
    queue_or_compute_wait,
    small_files,
    runtime_change,
    spot_instability,
    statement_regression,
    new_statement,
    performance_mode_change,
    step_regression,
    data_skew,
    spill,
]


def run_rules(ctx: Ctx) -> tuple[list[Suspect], list[str]]:
    """Run every rule. A failing rule is reported in limitations and skipped."""
    found: list[Suspect] = []
    limits: list[str] = []
    for rule in RULES:
        try:
            found.extend(rule(ctx))
        except Exception as e:  # noqa: BLE001 - one broken rule must not hide the others
            log.warning("joblens rule %s failed: %s", rule.__name__, e)
            limits.append(f"Rule {rule.__name__} failed and was skipped ({type(e).__name__}).")
    found.sort(key=lambda s: s.score, reverse=True)
    return found, limits


__all__ = ["RULES", "Ctx", "run_rules"]
