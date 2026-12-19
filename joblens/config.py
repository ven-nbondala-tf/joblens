"""Configuration: explicit arguments beat configure(), which beats JOBLENS_* env vars."""

from __future__ import annotations

import os
from dataclasses import dataclass, fields, replace
from typing import Any


@dataclass(frozen=True)
class Config:
    history_table: str = "joblens_runs"
    steps_table: str = "joblens_steps"
    billing_view: str | None = None
    query_history_view: str = "system.query.history"
    warehouse_id: str | None = None  # a SQL warehouse to read system tables from outside a job
    llm_endpoint: str | None = None
    rates_file: str | None = None
    z_threshold: float = 3.0
    ratio_threshold: float = 1.5
    warn_if_slower_pct: float | None = None
    fail_if_slower_pct: float | None = None
    baseline: int = 10
    slack_webhook: str | None = None
    store_sql_text: bool = False
    # A change must also be at least this large in absolute terms to be flagged.
    min_abs_change_s: float = 5.0
    min_pct_change: float = 10.0


_ENV_TYPES: dict[str, type] = {
    "history_table": str,
    "steps_table": str,
    "billing_view": str,
    "query_history_view": str,
    "warehouse_id": str,
    "llm_endpoint": str,
    "rates_file": str,
    "z_threshold": float,
    "ratio_threshold": float,
    "warn_if_slower_pct": float,
    "fail_if_slower_pct": float,
    "baseline": int,
    "slack_webhook": str,
    "store_sql_text": bool,
    "min_abs_change_s": float,
    "min_pct_change": float,
}

_configured: dict[str, Any] = {}


def _from_env() -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name, typ in _ENV_TYPES.items():
        raw = os.environ.get(f"JOBLENS_{name.upper()}")
        if raw is None or raw == "":
            continue
        try:
            out[name] = raw.lower() in ("1", "true", "yes") if typ is bool else typ(raw)
        except ValueError:
            continue  # a bad env value is ignored, never fatal
    return out


def configure(**kwargs: Any) -> None:
    """Set defaults for this process. Unknown names raise TypeError."""
    valid = {f.name for f in fields(Config)}
    bad = set(kwargs) - valid
    if bad:
        raise TypeError(f"Unknown joblens setting(s): {', '.join(sorted(bad))}")
    _configured.update(kwargs)


def reset() -> None:
    _configured.clear()


def get_config(**overrides: Any) -> Config:
    cfg = replace(Config(), **_from_env())
    cfg = replace(cfg, **_configured)
    explicit = {k: v for k, v in overrides.items() if v is not None}
    return replace(cfg, **explicit)
