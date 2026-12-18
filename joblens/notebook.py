"""Glue for the ready-made report notebook. The logic lives here so it can be tested."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from .api import diagnose
from .models import Report

log = logging.getLogger("joblens")


def _blank(x: Any) -> bool:
    return x is None or str(x).strip() == ""


def _int(x: Any) -> int | None:
    try:
        return None if _blank(x) else int(float(str(x).strip()))
    except ValueError:
        return None


def _float(x: Any) -> float | None:
    try:
        return None if _blank(x) else float(str(x).strip())
    except ValueError:
        return None


def _text(x: Any) -> str | None:
    return None if _blank(x) else str(x).strip()


def run_report(
    *,
    job_id: Any = None,
    run_id: Any = None,
    self_task_key: Any = None,
    warn_if_slower_pct: Any = None,
    baseline: Any = None,
    history_table: Any = None,
    slack_webhook: Any = None,
    slack_secret: Any = None,
    only_if_regressed: bool = True,
    get_secret: Callable[[str, str], str] | None = None,
    client: Any | None = None,
    spark: Any | None = None,
    show: bool = True,
) -> Report:
    """Diagnose the current job run, show it, optionally save it and notify. Never raises.

    All arguments may be the raw strings from notebook widgets. Empty strings mean "not set".
    ``slack_secret`` is ``"<scope>/<key>"`` and is read with ``get_secret`` so the webhook URL
    never has to appear in the job configuration.
    """
    report = diagnose(
        job_id=_int(job_id),
        run_id=_int(run_id),
        mode="in_job",
        self_task_key=_text(self_task_key),
        warn_if_slower_pct=_float(warn_if_slower_pct),
        baseline=_int(baseline),
        client=client,
    )
    if show:
        try:
            report.show()
        except Exception as e:  # noqa: BLE001 - showing must not fail the job
            log.warning("joblens could not show the report: %s", type(e).__name__)
    table = _text(history_table)
    if table:
        report.save(table, spark=spark)
    hook = _text(slack_webhook)
    secret = _text(slack_secret)
    if not hook and secret and get_secret is not None:
        try:
            scope, _, key = secret.partition("/")
            hook = get_secret(scope, key)
        except Exception as e:  # noqa: BLE001
            report.limitations.append(f"Could not read the Slack secret: {type(e).__name__}")
    if hook:
        report.notify(slack_webhook=hook, only_if_regressed=only_if_regressed)
    return report
