"""Time the steps inside your own code, so a slow run can be traced to a step.

    with joblens.track("load_orders"):
        df = spark.table(...)

    @joblens.track("transform")
    def transform(df): ...

Durations are kept in memory. ``flush()`` appends them to a Delta table, once, at the end of the
task, so timing a step never costs a table write. ``track`` never raises because of its own
bookkeeping. An exception from your code passes through unchanged and the step is recorded as
failed.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from contextlib import ContextDecorator
from dataclasses import dataclass
from datetime import datetime, timezone
from types import TracebackType
from typing import Any

from .config import get_config
from .report.save import _TABLE_RE, _active_spark

log = logging.getLogger("joblens")

COLUMNS: list[tuple[str, str]] = [
    ("recorded_at", "timestamp"),
    ("job_id", "bigint"),
    ("run_id", "bigint"),
    ("task_key", "string"),
    ("step", "string"),
    ("started_at", "timestamp"),
    ("duration_s", "double"),
    ("status", "string"),
]
DDL = ", ".join(f"{c} {t}" for c, t in COLUMNS)
MAX_BUFFER = 10_000


@dataclass
class StepRecord:
    step: str
    started_at: datetime
    duration_s: float
    status: str
    job_id: int | None
    run_id: int | None
    task_key: str | None


_lock = threading.Lock()
_buffer: list[StepRecord] = []
_ids: dict[str, Any] = {"job_id": None, "run_id": None, "task_key": None}


def set_run(job_id: Any = None, run_id: Any = None, task_key: str | None = None) -> None:
    """Say which job run this code belongs to. Pass the job's ``{{job.id}}`` and ``{{job.run_id}}``.

    ``run_id`` is the id of the whole job run, the same one ``diagnose`` uses.
    """
    with _lock:
        _ids.update(job_id=job_id, run_id=run_id, task_key=task_key)


def _int(x: Any) -> int | None:
    try:
        return None if x is None or str(x).strip() == "" else int(float(str(x).strip()))
    except ValueError:
        return None


def _identity(
    job_id: Any, run_id: Any, task_key: str | None
) -> tuple[int | None, int | None, str | None]:
    return (
        _int(job_id if job_id is not None else _ids["job_id"] or os.environ.get("JOBLENS_JOB_ID")),
        _int(run_id if run_id is not None else _ids["run_id"] or os.environ.get("JOBLENS_RUN_ID")),
        task_key or _ids["task_key"] or os.environ.get("JOBLENS_TASK_KEY") or None,
    )


class track(ContextDecorator):  # noqa: N801 - used like a function, behaves like a context manager
    def __init__(
        self,
        step: str,
        *,
        job_id: Any = None,
        run_id: Any = None,
        task_key: str | None = None,
        flush: bool = False,
        table: str | None = None,
        spark: Any | None = None,
    ) -> None:
        self.step = step
        self._args = (job_id, run_id, task_key)
        self._flush, self._table, self._spark = flush, table, spark
        self._starts: list[tuple[float, datetime]] = []

    def __enter__(self) -> track:
        self._starts.append((time.perf_counter(), datetime.now(timezone.utc).replace(tzinfo=None)))
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        try:
            t0, started = self._starts.pop()
            jid, rid, key = _identity(*self._args)
            rec = StepRecord(
                self.step,
                started,
                time.perf_counter() - t0,
                "failed" if exc_type else "ok",
                jid,
                rid,
                key,
            )
            with _lock:
                if len(_buffer) < MAX_BUFFER:
                    _buffer.append(rec)
            if self._flush:
                flush(self._table, spark=self._spark, quiet=True)
        except Exception as e:  # noqa: BLE001 - timing must never break the user's code
            log.warning("joblens track failed: %s", type(e).__name__)


def pending() -> list[StepRecord]:
    with _lock:
        return list(_buffer)


def clear() -> None:
    with _lock:
        _buffer.clear()


def _row(r: StepRecord, now: datetime) -> tuple[Any, ...]:
    return (now, r.job_id, r.run_id, r.task_key, r.step, r.started_at, r.duration_s, r.status)


def flush(table: str | None = None, *, spark: Any | None = None, quiet: bool = False) -> int:
    """Append the recorded steps to the steps table and empty the buffer. Returns rows written.

    Steps recorded without a run id (call ``set_run`` or pass ``run_id``) cannot be matched to a
    run later, so they are skipped. With ``quiet=True`` a failure is logged instead of raised.
    """
    try:
        name = table or get_config().steps_table
        if not _TABLE_RE.match(name):
            raise ValueError(f"Not a valid table name: {name!r}")
        with _lock:
            batch = list(_buffer)
        usable = [r for r in batch if r.run_id is not None]
        if len(usable) < len(batch):
            log.warning(
                "joblens: %d step(s) have no run id and were not saved", len(batch) - len(usable)
            )
        if usable:
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            sp = spark or _active_spark()
            sp.createDataFrame([_row(r, now) for r in usable], schema=DDL).write.mode(
                "append"
            ).saveAsTable(name)
        with _lock:
            del _buffer[: len(batch)]
        return len(usable)
    except Exception as e:  # noqa: BLE001
        if quiet:
            log.warning("joblens could not save steps: %s", type(e).__name__)
            return 0
        raise
