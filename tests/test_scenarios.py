"""One end-to-end scenario per rule, run through diagnose() on fixtures."""

import pytest

from joblens import api, diagnose

from .conftest import DAY, T0, FakeW, history, run_dict, task_dict

TARGET_ID = 100


def target_run(seconds=1200, *, commit="aaa111", queue_s=0, run_queue=0, **task_kw):
    t = task_dict("load", seconds=seconds, queue_s=queue_s, start=T0 + 10 * DAY, **task_kw)
    return run_dict(TARGET_ID, index=10, tasks=[t], commit=commit, queue_s=run_queue)


def run(target, n=10, **hist_kw):
    w = FakeW(history(n, commit="aaa111", **hist_kw) + [target])
    return diagnose(run_id=TARGET_ID, client=w)


def sizes(base_gib, target_gib):
    """An enricher that stands in for the table collector."""

    def enrich(w, snap, cfg):
        gib = target_gib if snap.run_id == TARGET_ID else base_gib
        snap.extras["input.bytes"] = gib * 1024**3
        snap.extras["input.rows"] = gib * 10_000_000
        return []

    return enrich


def test_code_change_with_flat_input_and_compute(monkeypatch):
    monkeypatch.setattr(api, "ENRICHERS", [sizes(100, 101)])
    r = run(target_run(2400, commit="bbb222"))
    assert r.status == "regressed"
    top = r.suspects[0]
    assert top.rule == "code_change" and top.confidence >= 0.8
    assert top.evidence["diff_url"] == "https://github.com/acme/etl/compare/aaa111...bbb222"
    assert top.evidence["regressed_tasks"].get("load", 0) > 1000
    assert top.explained_share and top.explained_share > 0.9
    assert "+100%" in r.headline and "bbb222"[:6] in r.summary


def test_code_change_without_input_data_has_lower_confidence():
    r = run(target_run(2400, commit="bbb222"))
    top = r.suspects[0]
    assert top.rule == "code_change" and top.confidence == pytest.approx(0.6)
    assert any("No input size data" in x for x in r.limitations)


def test_data_growth_explains_proportional_slowdown(monkeypatch):
    monkeypatch.setattr(api, "ENRICHERS", [sizes(100, 250)])
    r = run(target_run(3000))
    assert r.suspects[0].rule == "data_growth"
    assert r.suspects[0].explained_share == pytest.approx(1.0, abs=0.05)
    assert all(s.rule != "code_change" for s in r.suspects)


def test_cluster_config_change_reducing_workers():
    r = run(target_run(2400, workers=2))
    top = r.suspects[0]
    assert top.rule == "cluster_config_change"
    change = top.evidence["changes"][0]
    assert (change["before"], change["after"], change["reduces_capacity"]) == (
        "fixed 4",
        "fixed 2",
        True,
    )
    assert top.confidence == pytest.approx(0.85)


def test_queue_or_compute_wait_when_execution_is_flat():
    r = run(target_run(1800, setup_s=630))
    top = r.suspects[0]
    assert top.rule == "queue_or_compute_wait"
    assert top.evidence["setup_added_s"] == pytest.approx(600, abs=5)
    assert "capacity" in " ".join(top.fixes).lower()
    assert all(s.rule != "code_change" for s in r.suspects)


def test_run_level_queue_time_counts_as_waiting():
    r = run(target_run(1200, run_queue=900))
    assert r.suspects and r.suspects[0].rule == "queue_or_compute_wait"


def test_mixed_causes_are_ranked_and_commit_is_downweighted():
    r = run(target_run(3000, commit="bbb222", workers=2))
    rules = [s.rule for s in r.suspects]
    assert rules[0] == "cluster_config_change" and "code_change" in rules
    cc = next(s for s in r.suspects if s.rule == "code_change")
    assert cc.confidence < 0.4
    assert [s.score for s in r.suspects] == sorted([s.score for s in r.suspects], reverse=True)


def test_no_cause_found_still_gives_useful_output():
    r = run(target_run(2400))
    assert r.status == "regressed" and r.suspects == []
    assert "could not tie it to a single cause" in r.summary and "track()" in r.summary


def test_normal_run():
    r = run(target_run(1215))
    assert r.status == "normal" and r.suspects == []
    assert "normal range" in r.summary


def test_improved_run():
    r = run(target_run(500))
    assert r.status == "improved"


def test_insufficient_history_when_job_has_no_earlier_runs():
    w = FakeW([target_run(1200)])
    r = diagnose(run_id=TARGET_ID, client=w)
    assert r.status == "insufficient_history" and r.metrics == []
    assert "no earlier successful runs" in r.summary


def test_low_history_caps_confidence_and_says_so():
    full = run(target_run(2400, commit="bbb222"), n=10).suspects[0].confidence
    thin_report = run(target_run(2400, commit="bbb222"), n=2)
    assert thin_report.suspects[0].confidence < full
    assert any("fewer than 3" in x for x in thin_report.limitations)


def test_job_id_alone_picks_the_latest_completed_run():
    runs = history(6) + [target_run(1200)]
    runs.append(run_dict(200, index=11, life_cycle="RUNNING", result=None))
    r = diagnose(job_id=1, client=FakeW(runs))
    assert r.run_id == TARGET_ID


def test_warn_threshold_marks_smaller_slowdowns_as_regressed():
    base = run(target_run(1350))
    assert base.status == "normal"
    w = FakeW(history(10) + [target_run(1350)])
    r = diagnose(run_id=TARGET_ID, client=w, warn_if_slower_pct=10)
    assert r.status == "regressed"


def test_serverless_and_classic_detected_per_task():
    runs = [
        run_dict(
            i + 1,
            index=i,
            tasks=[
                task_dict("a", seconds=600, start=T0 + i * DAY),
                task_dict("b", seconds=600, serverless=True, start=T0 + i * DAY),
            ],
        )
        for i in range(6)
    ]
    runs.append(
        run_dict(
            TARGET_ID,
            index=6,
            tasks=[
                task_dict("a", seconds=600, start=T0 + 6 * DAY),
                task_dict("b", seconds=600, serverless=True, start=T0 + 6 * DAY),
            ],
        )
    )
    r = diagnose(run_id=TARGET_ID, client=FakeW(runs))
    assert r.compute_type == "mixed"


def test_data_growth_still_counts_when_start_up_time_dilutes_the_slowdown(monkeypatch):
    # input grew 150 percent, runtime only 50 percent (fixed start-up time): lower confidence
    monkeypatch.setattr(api, "ENRICHERS", [sizes(100, 250)])
    r = run(target_run(1800))
    growth = [s for s in r.suspects if s.rule == "data_growth"]
    assert growth and growth[0].confidence == pytest.approx(0.5, abs=0.05)
    assert growth[0].title == "Input grew 150%, while the runtime rose 50%"
    assert "in line with the slowdown" not in r.summary


def test_data_growth_ignored_when_runtime_barely_moves(monkeypatch):
    monkeypatch.setattr(api, "ENRICHERS", [sizes(100, 1000)])
    r = run(target_run(1500))  # +25 percent runtime against +900 percent input
    assert all(s.rule != "data_growth" for s in r.suspects)


def test_data_growth_leads_when_a_step_slowed_with_the_input(monkeypatch):
    import importlib

    dg = importlib.import_module("joblens.rules.data_growth")

    monkeypatch.setattr(api, "ENRICHERS", [sizes(100, 252)])
    real = dg._slowed_parts
    monkeypatch.setattr(dg, "_slowed_parts", lambda ctx: real(ctx) + [("step 'transform'", 140.0)])
    r = run(target_run(1650))  # +37 percent overall, diluted by fixed time
    assert r.suspects[0].rule == "data_growth"
    assert r.suspects[0].title == "Input grew 152%, and step 'transform' slowed 140% with it"
    assert "step 'transform' slowed 140% with it" in r.summary


def test_slowed_parts_reads_steps_statements_and_tasks():
    import importlib

    from joblens.config import get_config
    from joblens.models import MetricDiff, RunSnapshot, StatementDiff, StepDiff
    from joblens.rules.base import Ctx

    dg = importlib.import_module("joblens.rules.data_growth")
    ctx = Ctx(
        RunSnapshot(run_id=1),
        [],
        [
            MetricDiff(
                "task.w.duration_s",
                "task:w",
                "numeric",
                "s",
                48.0,
                None,
                77.0,
                60.0,
                flagged=True,
                direction="up",
            )
        ],
        get_config(),
        statements=[StatementDiff("f", "regressed", "", 20.0, 49.0)],
        steps=[StepDiff("transform", 21.0, 49.0, 133.3)],
    )
    got = dict(dg._slowed_parts(ctx))
    assert got["step 'transform'"] == 133.3 and round(got["a SQL statement"]) == 145
    assert got["task w"] == 60.0
