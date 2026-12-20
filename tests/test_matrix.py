"""Definition of done: every rule is the top cause on its own scenario, and the report stays
useful when every optional data source is denied."""

import pytest

from joblens import api, diagnose
from joblens.rules import RULES

from . import test_billing_eventlogs_llm as m7
from . import test_statements as m4
from . import test_tables_events_cost as m3
from . import test_track as m5
from .conftest import DAY, T0, FakeW, history, run_dict, task_dict

TARGET = 100


def target_run(**kw):
    t = task_dict("load", seconds=kw.pop("secs", 2400), start=T0 + 10 * DAY, **kw)
    return run_dict(TARGET, index=10, tasks=[t], commit=kw.pop("commit", "aaa111"))


def s_code_change():
    t = task_dict("load", seconds=2400, start=T0 + 10 * DAY)
    return diagnose(
        run_id=TARGET,
        client=FakeW(history(10) + [run_dict(TARGET, index=10, tasks=[t], commit="bbb222")]),
    )


def s_data_growth():
    def grow(w, snap, cfg):
        snap.extras["input.bytes"] = (200 if snap.run_id == TARGET else 100) * 1024**3
        return []

    api.ENRICHERS[:] = [grow]
    try:
        return diagnose(run_id=TARGET, client=FakeW(history(10) + [target_run()]))
    finally:
        api.ENRICHERS[:] = []


def s_cluster_config_change():
    t = task_dict("load", seconds=2400, start=T0 + 10 * DAY, workers=2)
    return diagnose(
        run_id=TARGET, client=FakeW(history(10) + [run_dict(TARGET, index=10, tasks=[t])])
    )


def s_queue_or_compute_wait():
    # Execution time is unchanged. Cluster start-up took 10 minutes longer than usual.
    t = task_dict("load", seconds=1800, setup_s=630, start=T0 + 10 * DAY)
    return diagnose(
        run_id=TARGET, client=FakeW(history(10) + [run_dict(TARGET, index=10, tasks=[t])])
    )


def s_small_files():
    adds = [(100, 1024**3)] + [(10, 1024**3 // 10)] * 9 + [(400, 1024**3 // 100)]
    return diagnose(
        run_id=TARGET,
        client=m3.W(history(10) + [m3.slow_target()]),
        inputs=["main.s.t"],
        spark=m3.FakeSpark(adds),
    )


def s_runtime_change():
    t = task_dict("load", seconds=2400, start=T0 + 10 * DAY, spark_version="16.4.x-scala2.12")
    return diagnose(
        run_id=TARGET, client=FakeW(history(10) + [run_dict(TARGET, index=10, tasks=[t])])
    )


def s_spot_instability():
    start = T0 + 10 * DAY
    ev = [m3._node_lost(start + 60_000 * i) for i in (1, 2, 3)]
    return diagnose(run_id=TARGET, client=m3.W(history(10) + [m3.slow_target()], ev))


def s_statement_regression():
    qs = m4.build([(m4.A, 60), (m4.B, 900)], [(m4.A, 60), (m4.B, 300)])
    return diagnose(run_id=TARGET, client=m4.W(m4.serverless_runs(), qs))


def s_new_statement():
    qs = m4.build([(m4.A, 60), (m4.NEW, 800)], [(m4.A, 60)])
    return diagnose(run_id=TARGET, client=m4.W(m4.serverless_runs(), qs))


def s_performance_mode_change():
    runs = m4.serverless_runs()
    for r in runs[:10]:
        r["effective_performance_target"] = "PERFORMANCE_OPTIMIZED"
    runs[10]["effective_performance_target"] = "STANDARD"
    return diagnose(run_id=TARGET, client=m4.W(runs, []))


def s_step_regression():
    return diagnose(
        run_id=TARGET, client=FakeW(m5.runs()), spark=m5.WSpark(step_rows=m5.steps_for(1800))
    )


def s_data_skew():
    target = m7.stage(1, T0 + 10 * DAY + 60_000, typical=2000, slow=120_000)
    w = m7.skew_world(target, lambda t: m7.stage(1, t + 60_000, typical=2000, slow=3000))
    return diagnose(run_id=TARGET, client=w)


def s_spill():
    target = m7.stage(1, T0 + 10 * DAY + 60_000, disk=60 * m7.MIB)
    w = m7.skew_world(target, lambda t: m7.stage(1, t + 60_000, disk=1 * m7.MIB))
    return diagnose(run_id=TARGET, client=w)


SCENARIOS = {
    "code_change": s_code_change,
    "data_growth": s_data_growth,
    "cluster_config_change": s_cluster_config_change,
    "queue_or_compute_wait": s_queue_or_compute_wait,
    "small_files": s_small_files,
    "runtime_change": s_runtime_change,
    "spot_instability": s_spot_instability,
    "statement_regression": s_statement_regression,
    "new_statement": s_new_statement,
    "performance_mode_change": s_performance_mode_change,
    "step_regression": s_step_regression,
    "data_skew": s_data_skew,
    "spill": s_spill,
}


def test_every_registered_rule_has_a_scenario():
    assert {r.__name__ for r in RULES} == set(SCENARIOS)


@pytest.mark.parametrize("rule", sorted(SCENARIOS))
def test_rule_is_the_top_cause_on_its_own_scenario(rule):
    r = SCENARIOS[rule]()
    assert r.status == "regressed"
    assert r.suspects, f"no suspect for {rule}"
    assert r.suspects[0].rule == rule, [s.rule for s in r.suspects]
    assert r.suspects[0].fixes and r.suspects[0].confidence > 0


# ------------------------------------------------- every optional source denied


class Denied:
    """Any attribute access or call fails, like a workspace where nothing is permitted."""

    def __getattr__(self, name):
        raise PermissionError(f"PERMISSION_DENIED: {name}")


class AllDeniedW(FakeW):
    clusters = Denied()
    query_history = Denied()
    workspace = Denied()
    files = Denied()
    dbfs = Denied()
    serving_endpoints = Denied()


class DeniedSpark:
    def sql(self, q):
        raise PermissionError("no access")

    def createDataFrame(self, *a, **k):  # noqa: N802
        raise PermissionError("no access")


def test_report_is_still_useful_with_every_optional_source_denied():
    runs = history(
        10,
        tasks_fn=lambda i, s: [
            task_dict("load", seconds=s, start=T0 + i * DAY, log_dest="/Volumes/c/s/l")
        ],
    )
    t = task_dict("load", seconds=2400, start=T0 + 10 * DAY, log_dest="/Volumes/c/s/l")
    w = AllDeniedW(runs + [run_dict(TARGET, index=10, tasks=[t], commit="bbb222")])
    r = diagnose(
        run_id=TARGET,
        client=w,
        spark=DeniedSpark(),
        inputs=["main.s.t"],
        billing_view="system.billing.usage",
        llm_endpoint="e",
    )
    assert r.status == "regressed" and r.suspects[0].rule == "code_change"
    assert "+" in r.headline and r.summary and r.narration == "template"
    assert r.limitations and not any("Traceback" in x for x in r.limitations)
    assert r.to_html() and r.to_markdown() and r.to_json()


def test_denied_jobs_api_in_job_mode_never_raises():
    class Dead:
        jobs = Denied()

    r = diagnose(run_id=TARGET, client=Dead(), mode="in_job")
    assert r.status == "insufficient_history" and r.limitations
