"""Billed cost from the billing system tables (opt-in, needs SELECT on the billing view).

Set ``billing_view`` to ``system.billing.usage`` or to your own view with the same columns. The
cost is DBUs times the list price. It does not include discounts or cloud infrastructure cost.
Billing rows arrive hours after a run ends, so a recent run may have none yet.
"""

from __future__ import annotations

from ..models import RunSnapshot
from ..report.save import _TABLE_RE
from ..session import Session
from .tables import _quote

PRICES = "system.billing.list_prices"


def enrich_billing(s: Session, snap: RunSnapshot, *, is_target: bool) -> list[str]:
    view = s.cfg.billing_view
    if not view or snap.in_progress:
        return []
    if not _TABLE_RE.match(view):
        return [f"billing_view {view!r} is not a valid table name."] if is_target else []
    spark = s.get_spark()
    if spark is None:
        return ["There is no Spark session, so billing data was skipped."] if is_target else []
    q = (
        "SELECT SUM(u.usage_quantity) AS dbus, "
        "SUM(u.usage_quantity * p.pricing.default) AS usd, "
        "COUNT(p.sku_name) AS priced, COUNT(*) AS n "
        f"FROM {_quote(view)} u LEFT JOIN {_quote(PRICES)} p "
        "ON u.sku_name = p.sku_name AND u.cloud = p.cloud AND u.usage_unit = p.usage_unit "
        "AND u.usage_end_time >= p.price_start_time "
        "AND (p.price_end_time IS NULL OR u.usage_end_time < p.price_end_time) "
        f"WHERE u.usage_metadata.job_run_id = '{int(snap.run_id)}'"
    )
    try:
        rows = spark.sql(q).collect()
    except Exception as e:  # noqa: BLE001
        return [f"Could not read billing data ({type(e).__name__})."] if is_target else []
    row = rows[0] if rows else None
    d = (row.asDict() if hasattr(row, "asDict") else dict(row)) if row is not None else {}
    n = int(d.get("n") or 0)
    if n == 0 or d.get("dbus") is None:
        return (
            [
                "No billing rows exist for this run yet. Billing data can lag by several hours, "
                "so cost falls back to an estimate."
            ]
            if is_target
            else []
        )
    snap.extras["cost.billed_dbus"] = float(d["dbus"])
    limits: list[str] = []
    priced = int(d.get("priced") or 0)
    if priced and d.get("usd") is not None:
        snap.extras["cost.billed_usd"] = float(d["usd"])
        if priced < n and is_target:
            limits.append("Some billed usage had no list price, so the cost is a lower bound.")
    elif is_target:
        limits.append("Billed DBUs were found but no list price matched, so no dollar cost.")
    return limits
