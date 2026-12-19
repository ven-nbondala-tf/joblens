"""Billed cost from the billing system tables (opt-in, needs SELECT on the billing view).

Set ``billing_view`` to ``system.billing.usage`` or to your own view with the same columns. The
cost is DBUs times the list price. It does not include discounts or cloud infrastructure cost.
Billing rows arrive hours after a run ends, so a recent run may have none yet.

The tables are read with Spark inside a job or notebook, or through a SQL warehouse when you
pass ``warehouse_id``. All runs are read in one query.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from ..models import RunSnapshot
from ..report.save import _TABLE_RE
from ..session import Session
from .queries import _run_sql, time_window
from .tables import _quote

PRICES = "system.billing.list_prices"
_KEYS = ("job_run_id", "dbus", "usd", "priced", "n")


def _query(view: str, snaps: list[RunSnapshot]) -> str:
    ids = ", ".join(f"'{int(x.run_id)}'" for x in snaps)
    lo, hi = time_window(snaps)  # usage_date is a date: from the first run's day to the day after
    first, last = lo.date(), hi.date() + timedelta(days=1)
    return (
        "SELECT u.usage_metadata.job_run_id AS job_run_id, SUM(u.usage_quantity) AS dbus, "
        "SUM(u.usage_quantity * p.pricing.default) AS usd, "
        "COUNT(p.sku_name) AS priced, COUNT(*) AS n "
        f"FROM {_quote(view)} u LEFT JOIN {_quote(PRICES)} p "
        "ON u.sku_name = p.sku_name AND u.cloud = p.cloud AND u.usage_unit = p.usage_unit "
        "AND u.usage_end_time >= p.price_start_time "
        "AND (p.price_end_time IS NULL OR u.usage_end_time < p.price_end_time) "
        f"WHERE u.usage_date BETWEEN DATE '{first:%Y-%m-%d}' AND DATE '{last:%Y-%m-%d}' "
        f"AND u.usage_metadata.job_run_id IN ({ids}) GROUP BY u.usage_metadata.job_run_id"
    )


def _row(row: Any) -> dict[str, Any]:
    if hasattr(row, "asDict"):
        row = row.asDict()
    return dict(row) if isinstance(row, dict) else dict(zip(_KEYS, list(row), strict=False))


def _num(x: Any) -> float | None:
    try:
        return None if x is None else float(x)
    except (TypeError, ValueError):
        return None


def prefetch(s: Session, snaps: list[RunSnapshot]) -> None:
    """Read billing for every run at once. Stores the outcome in the session cache."""
    view = s.cfg.billing_view
    todo = [x for x in snaps if not x.in_progress]
    if not view or not todo:
        return
    if not _TABLE_RE.match(view):
        s.cache["billing_error"] = f"billing_view {view!r} is not a valid table name."
        return
    try:
        rows = _run_sql(s, _query(view, todo))
    except Exception as e:  # noqa: BLE001
        s.cache["billing_error"] = f"Could not read billing data ({type(e).__name__})."
        return
    if rows is None:
        s.cache["billing_error"] = (
            "There is no Spark session or warehouse_id, so billing data was skipped."
        )
        return
    got: dict[int, dict[str, Any]] = {}
    for r in rows:
        d = _row(r)
        try:
            got[int(d["job_run_id"])] = d
        except (TypeError, ValueError, KeyError):
            continue
    s.cache["billing"] = got


def enrich_billing(s: Session, snap: RunSnapshot, *, is_target: bool) -> list[str]:
    if not s.cfg.billing_view or snap.in_progress:
        return []
    if "billing" not in s.cache and "billing_error" not in s.cache:
        prefetch(s, [snap])  # called on its own, without a batch
    if "billing_error" in s.cache:
        return [s.cache["billing_error"]] if is_target else []
    d = s.cache["billing"].get(snap.run_id)
    dbus = _num(d.get("dbus")) if d else None
    if not d or dbus is None or int(d.get("n") or 0) == 0:
        return (
            [
                "No billing rows exist for this run yet. Billing data can lag by several hours, "
                "so cost falls back to an estimate."
            ]
            if is_target
            else []
        )
    snap.extras["cost.billed_dbus"] = dbus
    usd = _num(d.get("usd"))
    priced, n = int(d.get("priced") or 0), int(d.get("n") or 0)
    limits: list[str] = []
    if priced and usd is not None:
        snap.extras["cost.billed_usd"] = usd
        if priced < n and is_target:
            limits.append("Some billed usage had no list price, so the cost is a lower bound.")
    elif is_target:
        limits.append("Billed DBUs were found but no list price matched, so no dollar cost.")
    return limits
