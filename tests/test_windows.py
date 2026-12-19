"""System table queries are bounded in time, and limits are reported per run."""

from types import SimpleNamespace as NS

from joblens import diagnose
from joblens.collectors import billing, queries
from joblens.models import RunSnapshot
from joblens.session import Session

from .test_milestone4 import TARGET, A, W, serverless_runs
from .test_system_queries import SysSpark, rows_for, world

H = 3_600_000


def snap(rid, start, end=None):
    return RunSnapshot(run_id=rid, start_ms=start, end_ms=end)


def test_window_covers_runs_with_an_hour_of_slack():
    lo, hi = queries.time_window([snap(1, 10 * H, 11 * H), snap(2, 20 * H, 21 * H)])
    assert (lo.timestamp(), hi.timestamp()) == (9 * 3600, 22 * 3600)


def test_window_for_running_run_reaches_now():
    lo, hi = queries.time_window([RunSnapshot(run_id=1, start_ms=0, in_progress=True)])
    assert hi.year >= 2025 and lo.year == 1969


def test_statement_query_has_time_bounds():
    sp = SysSpark(world([(A, 60)], [(A, 60)]))
    diagnose(run_id=TARGET, client=W(serverless_runs(), []), spark=sp)
    q = next(x for x in sp.queries if "query_source" in x)
    assert "start_time >= TIMESTAMP '" in q and "start_time < TIMESTAMP '" in q


def test_billing_query_has_date_bounds():
    q = billing._query("system.billing.usage", [snap(7, 10 * H, 11 * H)])
    assert "usage_date BETWEEN DATE '1970-01-01' AND DATE '1970-01-02'" in q
    assert "job_run_id IN ('7')" in q


def test_row_limit_is_reported_only_for_the_run_that_hit_it(monkeypatch):
    monkeypatch.setattr(queries, "MAX_ROWS", 3)
    rows = {1: rows_for([("select 1", 1)] * 5), 2: rows_for([("select 2", 1)])}
    sp = SysSpark(rows)
    s = Session(NS(query_history_view="system.query.history", warehouse_id=None), None, spark=sp)
    s.cfg = NS(query_history_view="system.query.history", warehouse_id=None, store_sql_text=False)
    queries._fetch(s, [snap(1, H, 2 * H), snap(2, H, 2 * H)])
    assert s.cache["stmts_cut"] == {1}


def test_lag_message_names_the_run_and_the_fix():
    sp = SysSpark({})
    r = diagnose(run_id=TARGET, client=W(serverless_runs(), []), spark=sp)
    text = " ".join(r.limitations)
    assert f"diagnose(run_id={TARGET})" in text and "15 minutes" in text
