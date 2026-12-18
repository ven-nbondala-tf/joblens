"""Small formatting helpers."""

from __future__ import annotations


def seconds(s: float | None) -> str:
    if s is None:
        return "n/a"
    s = float(s)
    if s < 90:
        return f"{s:.0f} s"
    if s < 5400:
        return f"{s / 60:.0f} min"
    return f"{s / 3600:.1f} h"


def pct(p: float | None, digits: int = 0) -> str:
    if p is None:
        return "n/a"
    return f"{p:+.{digits}f}%"


def size(b: float | None) -> str:
    if b is None:
        return "n/a"
    b = float(b)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(b) < 1024 or unit == "TiB":
            return f"{b:.0f} {unit}" if unit == "B" else f"{b:.1f} {unit}"
        b /= 1024
    return f"{b:.1f} TiB"


def metric_value(value: float | str | None, unit: str) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, str):
        return value
    if unit == "s":
        return seconds(value)
    if unit == "bytes":
        return size(value)
    return f"{value:,.0f}"
