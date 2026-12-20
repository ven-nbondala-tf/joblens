"""Statements from system.query.history, through Spark or a SQL warehouse."""

from types import SimpleNamespace as NS

from joblens import cli, diagnose
from joblens.collectors import queries

from .conftest import FakeW
from .test_statements import NEW, TARGET, A, B, W, serverless_runs

MIB = 1024**2


def ids_in(q):
    """The run ids in `job_run_id IN ('1', '2', ...)`."""
    inside = q.split("job_run_id IN (")[1].split(")")[0]
    return [int(x.strip().strip("'")) for x in inside.split(",")]


def rows_for(texts_secs, spill=0):
    """(statement_text, type, status, total_ms, task_ms, read_bytes, spilled_bytes)"""
    return [
        (t, "SELECT", "FINISHED", int(s * 1000), int(s * 4000), 10, spill) for t, s in texts_secs
    ]


class SysSpark:
    """Answers the system table query per run id."""

    def __init__(self, by_run, fail=False, as_dict=False):
        self.by_run, self.fail, self.as_dict, self.queries = by_run, fail, as_dict, []
        self.batches = []

    def sql(self, q):
        self.queries.append(q)
        if "system" not in q or "query_source" not in q:
            return NS(collect=lambda: [])
        if self.fail:
            raise PermissionError("no access")
        self.batches.append(ids_in(q))
        rows = []
        for rid in ids_in(q):
            for r in self.by_run.get(rid, []):
                rows.append(
                    dict(zip([*queries._NAMES, "job_run_id"], (*r, str(rid)), strict=True))
                    if self.as_dict
                    else (*r, str(rid))
                )
        return NS(collect=lambda: rows)


def world(target, base, **kw):
    by = {i + 1: rows_for(base) for i in range(10)}
    by[TARGET] = rows_for(target, **kw)
    return by


def test_system_table_is_primary_and_finds_regressed_statements():
    sp = SysSpark(world([(A, 60), (B, 900)], [(A, 60), (B, 300)]))
    r = diagnose(run_id=TARGET, client=W(serverless_runs(), []), spark=sp)
    top = r.suspects[0]
    assert top.rule == "statement_regression"
    assert r.statements[0].baseline_s == 300 and r.statements[0].target_s == 900
    q = next(x for x in sp.queries if "query_source" in x)
    assert "`system`.`query`.`history`" in q and "'100'" in q and "LIMIT 55000" in q
    assert len([x for x in sp.queries if "query_source" in x]) == 1  # one query for all 11 runs
    assert sorted(sp.batches[0]) == [*range(1, 11), 100]


def test_dict_rows_and_new_statements_work():
    sp = SysSpark(world([(A, 60), (NEW, 800)], [(A, 60)]), as_dict=True)
    r = diagnose(run_id=TARGET, client=W(serverless_runs(), []), spark=sp)
    assert "new_statement" in [s.rule for s in r.suspects]


def test_spill_comes_from_system_table_column():
    sp = SysSpark(world([(A, 60)], [(A, 60)], spill=900 * MIB))
    by = sp.by_run
    for i in range(1, 11):
        by[i] = rows_for([(A, 60)], spill=1 * MIB)
    r = diagnose(run_id=TARGET, client=W(serverless_runs(), []), spark=sp)
    assert "spill" in [s.rule for s in r.suspects]


def test_system_table_failure_falls_back_to_the_rest_api_with_a_limitation():
    from .test_statements import build

    qs = build([(A, 60), (B, 900)], [(A, 60), (B, 300)])
    r = diagnose(run_id=TARGET, client=W(serverless_runs(), qs), spark=SysSpark({}, fail=True))
    assert any("history API was used instead" in x for x in r.limitations)
    assert r.suspects[0].rule == "statement_regression"  # the REST path still worked


def test_empty_system_table_says_so_instead_of_blaming_the_api():
    r = diagnose(run_id=TARGET, client=W(serverless_runs(), []), spark=SysSpark({}))
    assert any("has no statements for run 100" in x for x in r.limitations)
    assert not any("does not list SQL" in x for x in r.limitations)


def test_invalid_view_name_is_rejected_without_running_sql():
    sp = SysSpark(world([(A, 60)], [(A, 60)]))
    r = diagnose(
        run_id=TARGET,
        client=W(serverless_runs(), []),
        spark=sp,
        query_history_view="x; drop table y",
    )
    assert any("Could not read x; drop table y (ValueError)" in x for x in r.limitations)
    assert not any("query_source" in q for q in sp.queries)


# ----------------------------------------------------------------- SQL warehouse


class Exec:
    def __init__(self, by_run, state="SUCCEEDED"):
        self.by_run, self.state, self.calls = by_run, state, []

    def execute_statement(self, warehouse_id, statement, wait_timeout, on_wait_timeout):
        from databricks.sdk.service.sql import StatementState

        self.calls.append((warehouse_id, statement, wait_timeout, on_wait_timeout.value))
        rows = [
            [str(c) for c in r] + [str(rid)]  # the API returns every value as a string
            for rid in ids_in(statement)
            for r in self.by_run.get(rid, [])
        ]
        return NS(
            status=NS(state=StatementState(self.state)),
            result=NS(data_array=rows),
        )


def warehouse_world(state="SUCCEEDED"):
    w = W(serverless_runs(), [])
    w.statement_execution = Exec(world([(A, 60), (B, 900)], [(A, 60), (B, 300)]), state)
    return w


def test_warehouse_is_used_when_there_is_no_spark_session():
    w = warehouse_world()
    r = diagnose(run_id=TARGET, client=w, warehouse_id="wh-1")
    assert r.suspects[0].rule == "statement_regression"
    wid, stmt, wait, on_timeout = w.statement_execution.calls[0]
    assert (wid, wait, on_timeout) == ("wh-1", "30s", "CANCEL")


def test_no_executor_and_no_rest_statements_points_to_the_fix():
    r = diagnose(run_id=TARGET, client=W(serverless_runs(), []))
    assert any("pass warehouse_id" in x for x in r.limitations)


def test_warehouse_that_does_not_finish_is_a_limitation_and_falls_back():
    r = diagnose(run_id=TARGET, client=warehouse_world("CANCELED"), warehouse_id="wh-1")
    assert any("did not finish" in x or "history API was used instead" in x for x in r.limitations)
    assert r.status == "regressed"


def test_cli_passes_warehouse_id(capsys):
    w = warehouse_world()
    code = cli.main(["diagnose", "--run-id", str(TARGET), "--warehouse-id", "wh-9"], client=w)
    assert code == 0 and w.statement_execution.calls[0][0] == "wh-9"
    assert "statement_regression" not in capsys.readouterr().err


def test_classic_runs_never_query_the_system_table():
    sp = SysSpark({})
    from .test_statements import DAY, T0, history, run_dict, task_dict

    runs = history(10) + [
        run_dict(TARGET, index=10, tasks=[task_dict("load", seconds=2400, start=T0 + 10 * DAY)])
    ]
    diagnose(run_id=TARGET, client=FakeW(runs), spark=sp)
    assert not any("query_source" in q for q in sp.queries)


def test_no_cause_advice_does_not_mention_cluster_logs_on_serverless():
    r = diagnose(run_id=TARGET, client=W(serverless_runs(), []))
    assert r.status == "regressed" and not r.suspects
    assert "track()" in r.summary and "cluster log delivery" not in r.summary


def test_billing_through_a_warehouse_in_one_call():
    w = warehouse_world()
    calls = []
    real = w.statement_execution.execute_statement

    def spy(**kw):
        calls.append(kw["statement"])
        if "list_prices" in kw["statement"]:
            from databricks.sdk.service.sql import StatementState

            rows = [[str(i), "100.0", "10.0", "5", "5"] for i in [*range(1, 11), TARGET]]
            rows[-1] = [str(TARGET), "200.0", "30.0", "5", "5"]
            return NS(status=NS(state=StatementState.SUCCEEDED), result=NS(data_array=rows))
        return real(**kw)

    w.statement_execution.execute_statement = spy
    r = diagnose(run_id=TARGET, client=w, warehouse_id="wh-1", billing_view="system.billing.usage")
    assert r.cost.kind == "exact" and r.cost.value == 30.0 and 190 < r.cost.pct_change < 210
    assert len([c for c in calls if "list_prices" in c]) == 1


def test_system_table_queries_are_limited_to_the_runs_time_range():
    sp = SysSpark(world([(A, 60)], [(A, 60)]))
    diagnose(run_id=TARGET, client=W(serverless_runs(), []), spark=sp)
    q = next(x for x in sp.queries if "query_source" in x)
    assert "start_time >= timestamp_millis(" in q and "start_time < timestamp_millis(" in q
    lo = int(q.split("start_time >= timestamp_millis(")[1].split(")")[0])
    hi = int(q.split("start_time < timestamp_millis(")[1].split(")")[0])
    snaps = [queries.window([NS(start_ms=1000, end_ms=2000)])]
    assert snaps == [(1000 - queries.WINDOW_PAD_MS, 2000 + queries.WINDOW_PAD_MS)]
    assert lo < hi


def test_recent_run_without_statements_says_when_to_rerun():
    import time

    from joblens.config import get_config
    from joblens.models import RunSnapshot, TaskSnapshot
    from joblens.session import Session

    now = int(time.time() * 1000)
    snap = RunSnapshot(
        run_id=7,
        start_ms=now - 60_000,
        end_ms=now,
        tasks=[TaskSnapshot("t", compute_kind="serverless")],
    )
    s = Session(w=W([], []), cfg=get_config(), job=None, inputs=None, spark=SysSpark({}))
    lim = queries.enrich_queries(s, snap)
    assert any("diagnose(run_id=7) again in about 15 minutes" in x for x in lim)
