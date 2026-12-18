"""Exceptions raised on purpose. joblens raises nothing else in in_job mode."""

from __future__ import annotations


class JoblensError(RuntimeError):
    """No report can be produced at all (no auth, unknown run). Not raised in in_job mode."""


class SlowerThanThreshold(JoblensError):
    """Raised by Report.raise_if_slower() when the opt-in failure threshold is crossed."""
