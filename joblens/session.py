"""Per-diagnose state shared by the optional collectors (enrichers)."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any

from .config import Config


@dataclass
class Session:
    w: Any
    cfg: Config
    job: Any | None = None
    inputs: list[str] | None = None  # explicit input tables from the caller
    spark: Any | None = None
    cache: dict[str, Any] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _spark_tried: bool = False

    def get_spark(self) -> Any | None:
        """The caller's Spark session, or the active one, or None when there is no Spark."""
        if self.spark is not None or self._spark_tried:
            return self.spark
        self._spark_tried = True
        try:
            from pyspark.sql import SparkSession

            self.spark = SparkSession.getActiveSession()
        except Exception:  # noqa: BLE001 - pyspark is optional
            self.spark = None
        return self.spark
