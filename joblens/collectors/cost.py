"""Estimated cost (Tier 0): node-hours for classic tasks, dollars only with your own rates.

joblens never invents prices. Without a rates file the cost is shown as node-hours, which still
shows whether a run was relatively more expensive. With a rates file
(``node_types: {<node type>: <dollars per node hour>}``) it also gives an estimate in dollars.
"""

from __future__ import annotations

from typing import Any

import yaml

from ..config import Config
from ..models import RunSnapshot
from .clusters import initial_workers


def load_rates(path: str | None) -> tuple[dict[str, float], str | None]:
    if not path:
        return {}, None
    try:
        with open(path, encoding="utf-8") as f:
            data: Any = yaml.safe_load(f) or {}
        rates = {str(k): float(v) for k, v in (data.get("node_types") or {}).items()}
        return rates, None
    except Exception as e:  # noqa: BLE001
        return {}, f"Could not read the rates file ({type(e).__name__})."


def enrich_cost(snap: RunSnapshot, cfg: Config) -> list[str]:
    limits: list[str] = []
    rates, err = load_rates(cfg.rates_file)
    if err:
        limits.append(err)
    node_h = 0.0
    dollars = 0.0
    priced = True
    any_classic = False
    for t in snap.tasks:
        if t.compute_kind != "classic" or not t.duration_s:
            continue
        any_classic = True
        workers = snap.extras.get(f"task.{t.task_key}.workers_observed")
        if workers is None:
            workers = initial_workers(t)
        if workers is None:
            continue
        hours = t.duration_s / 3600.0
        node_h += (workers + 1.0) * hours  # plus the driver
        worker_rate = rates.get(t.compute.get("node_type", ""))
        driver_rate = rates.get(
            t.compute.get("driver_node_type", "") or t.compute.get("node_type", "")
        )
        if worker_rate is None or driver_rate is None:
            priced = False
        else:
            dollars += workers * hours * worker_rate + hours * driver_rate
    if not any_classic:
        return limits
    snap.extras["cost.node_hours"] = round(node_h, 4)
    if rates and priced:
        snap.extras["cost.estimated_usd"] = round(dollars, 4)
    elif rates:
        limits.append(
            "The rates file has no price for some node types used, so no dollar estimate."
        )
    return limits
