"""track(), the steps collector and step_regression."""

import importlib
import time

import pytest

import joblens
from joblens import diagnose
from joblens import track as track_mod
from joblens.track import COLUMNS, DDL, clear, flush, pending, set_run

from .conftest import DAY, T0, FakeW, history, run_dict, task_dict

TARGET = 100


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    clear()
    set_run(None, None, None)
    for k in ("JOBLENS_JOB_ID", "JOBLENS_RUN_ID", "JOBLENS_TASK_KEY"):
        monkeypatch.delenv(k, raising=False)
    yield
    clear()


class Writer:
    def __init__(self, spark):
        self.spark = spark

    def mode(self, m):
        self.spark.mode = m
        return self

    def saveAsTable(self, name):  # noqa: N802
        self.spark.saved.append((name, self.rows))


class WSpark:
    def __init__(self, fail=False, step_rows=None, sql_error=None):
        self.saved, self.mode, self.fail = [], None, fail
        self.step_rows, self.sql_error, self.queries = step_rows or {}, sql_error, []

    def createDataFrame(self, rows, schema):  # noqa: N802
        if self.fail:
            raise RuntimeError("down")
        assert schema == DDL
        w = Writer(self)
        w.rows = rows
        self.write = w
        return self

    def sql(self, q):
        self.queries.append(q)
        if self.sql_error:
            raise Exception(self.sql_error)
        rid = int(q.split("run_id = ")[1].split()[0])
        rows = [{"step": k, "d": v} for k, v in self.step_rows.get(rid, {}).items()]

        class R:
            def collect(self_inner):
                return rows

        return R()


def test_track_times_a_block_and_a_decorated_function():
    set_run(1, 2, "load")
    with track_mod("a"):
        time.sleep(0.02)

    @joblens.track("b")
    def f(x):
        return x + 1

    assert f(1) == 2 and f(2) == 3
    recs = pending()
    assert [r.step for r in recs] == ["a", "b", "b"]
    assert recs[0].duration_s >= 0.02 and recs[0].status == "ok"
    assert (recs[0].job_id, recs[0].run_id, recs[0].task_key) == (1, 2, "load")


def test_exception_passes_through_and_step_is_marked_failed():
    with pytest.raises(ZeroDivisionError):
        with track_mod("boom", run_id=5):
            raise ZeroDivisionError
    assert pending()[0].status == "failed" and pending()[0].run_id == 5


def test_identity_precedence_explicit_then_set_run_then_env(monkeypatch):
    monkeypatch.setenv("JOBLENS_RUN_ID", "30")
    with track_mod("e"):
        pass
    set_run(None, 20)
    with track_mod("s"):
        pass
    with track_mod("x", run_id="10"):
        pass
    assert [r.run_id for r in pending()] == [30, 20, 10]


def test_flush_writes_one_batch_and_clears():
    sp = WSpark()
    for n in ("a", "b"):
        with track_mod(n, job_id=1, run_id=2):
            pass
    assert flush("ops.steps", spark=sp) == 2
    name, rows = sp.saved[0]
    assert name == "ops.steps" and len(rows) == 2 and len(rows[0]) == len(COLUMNS)
    assert pending() == [] and sp.mode == "append"


def test_flush_default_table_comes_from_config(monkeypatch):
    monkeypatch.setenv("JOBLENS_STEPS_TABLE", "x.y")
    with track_mod("a", run_id=1):
        pass
    sp = WSpark()
    flush(spark=sp)
    assert sp.saved[0][0] == "x.y"


def test_steps_without_run_id_are_not_saved():
    with track_mod("a"):
        pass
    sp = WSpark()
    assert flush("t", spark=sp) == 0 and sp.saved == []


def test_flush_failure_raises_but_keeps_data_and_quiet_swallows():
    with track_mod("a", run_id=1):
        pass
    with pytest.raises(RuntimeError):
        flush("t", spark=WSpark(fail=True))
    assert len(pending()) == 1
    assert flush("t", spark=WSpark(fail=True), quiet=True) == 0
    with pytest.raises(ValueError):
        flush("bad name; drop", spark=WSpark())


def test_track_with_flush_true_never_breaks_the_caller():
    with track_mod("a", run_id=1, flush=True, table="t", spark=WSpark(fail=True)):
        value = 42
    assert value == 42


def test_track_bookkeeping_errors_are_swallowed(monkeypatch):
    mod = importlib.import_module("joblens.track")  # the package attribute is the class
    monkeypatch.setattr(mod, "_identity", lambda *a: 1 / 0)
    with track_mod("a"):
        ok = True
    assert ok


# ------------------------------------------------------------------- diagnose


def runs():
    return history(10) + [
        run_dict(TARGET, index=10, tasks=[task_dict("load", seconds=2400, start=T0 + 10 * DAY)])
    ]


def steps_for(target_load, target_xform=60):
    out = {i + 1: {"load": 600.0 + i, "transform": 60.0} for i in range(10)}
    out[TARGET] = {"load": target_load, "transform": target_xform}
    return out


def test_step_regression_names_the_slow_step():
    sp = WSpark(step_rows=steps_for(1800))
    r = diagnose(run_id=TARGET, client=FakeW(runs()), spark=sp)
    top = r.suspects[0]
    assert top.rule == "step_regression" and "'load'" in top.title and top.confidence >= 0.7
    assert [s.step for s in r.steps] == ["load"]
    assert r.steps[0].baseline_s == 604.5 and r.steps[0].pct_change > 100
    assert "`ops`" not in " ".join(sp.queries[:1]) and "`joblens_steps`" in sp.queries[0]


def test_unchanged_steps_give_no_step_suspect():
    r = diagnose(run_id=TARGET, client=FakeW(runs()), spark=WSpark(step_rows=steps_for(605)))
    assert r.steps == [] and "step_regression" not in [s.rule for s in r.suspects]


def test_missing_steps_table_is_silent_and_queried_once():
    sp = WSpark(sql_error="[TABLE_OR_VIEW_NOT_FOUND] The table cannot be found")
    r = diagnose(run_id=TARGET, client=FakeW(runs()), spark=sp)
    assert not any("steps table" in x.lower() for x in r.limitations)
    assert len([q for q in sp.queries if "joblens_steps" in q]) == 1


def test_other_steps_table_errors_are_limitations():
    r = diagnose(run_id=TARGET, client=FakeW(runs()), spark=WSpark(sql_error="permission denied"))
    assert any("Could not read the steps table" in x for x in r.limitations)
    assert r.status == "regressed"


def test_steps_table_setting_is_used():
    sp = WSpark(step_rows=steps_for(1800))
    diagnose(run_id=TARGET, client=FakeW(runs()), spark=sp, steps_table="ops.timings")
    assert "`ops`.`timings`" in sp.queries[0]
