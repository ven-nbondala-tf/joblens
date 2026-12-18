"""Detect where joblens is running. Nothing here touches the JVM or SparkContext."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any


def _ipython_ns() -> dict[str, Any]:
    try:
        from IPython import get_ipython

        ip = get_ipython()
        return dict(ip.user_ns) if ip is not None else {}
    except Exception:  # noqa: BLE001 - IPython is optional
        return {}


def find_display_html() -> Callable[[str], Any] | None:
    """Databricks injects displayHTML into the notebook namespace. Returns it, or None."""
    fn = _ipython_ns().get("displayHTML")
    return fn if callable(fn) else None


def find_dbutils() -> Any | None:
    return _ipython_ns().get("dbutils")


def display_html(html: str) -> bool:
    """Show HTML in a notebook. Returns False when there is no notebook to show it in."""
    fn = find_display_html()
    if fn is None:
        return False
    try:
        fn(html)
        return True
    except Exception:  # noqa: BLE001
        return False
