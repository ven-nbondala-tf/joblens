"""Failure handling: denied collectors, in_job mode never raises, broken parts are isolated."""

import json

import pytest

from joblens import api, configure, diagnose
from joblens import rules as rules_pkg
from joblens.analysis import compare as compare_mod
from joblens.api import JoblensError
from joblens.config import get_config
from joblens.report.render_text import render_text

from .conftest import DAY, T0, FakeW, history, run_dict, task_dict

TARGET_ID = 100


def world(seconds=2400, **kw):
    t = task_dict("load", seconds=seconds, start=T0 + 10 * DAY)
    return history(10) + [run_dict(TARGET_ID, index=10, tasks=[t], **kw)]


def test_denied_job_definition_and_history_still_gives_a_report():
    w = FakeW(world(), deny={"get", "list_runs"})
    r = diagnose(run_id=TARGET_ID, client=w)
    assert r.status == "insufficient_history"
    assert any("job definition" in x for x in r.limitations)
    assert any("Could not list runs" in x for x in r.limitations)


def test_denied_job_definition_only_is_a_limitation_not_a_failure():
    w = FakeW(world(), deny={"get"})
    r = diagnose(run_id=TARGET_ID, client=w)
    assert r.status == "regressed"
    assert any("job definition" in x for x in r.limitations)


def test_unreadable_run_raises_in_adhoc_but_never_in_job():
    w = FakeW(world(), deny={"get_run"})
    with pytest.raises(JoblensError):
        diagnose(run_id=TARGET_ID, client=w)
    r = diagnose(run_id=TARGET_ID, client=w, mode="in_job")
    assert r.status == "insufficient_history" and r.limitations


def test_in_job_never_raises_even_if_analysis_and_rendering_blow_up(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("secret-token-abc should never be echoed in full" * 20)

    monkeypatch.setattr(compare_mod, "compare", boom)
    r = diagnose(run_id=TARGET_ID, client=FakeW(world()), mode="in_job")
    assert r.limitations and "RuntimeError" in r.limitations[-1]
    assert len(r.limitations[-1]) < 260
    assert "REGRESSED" not in render_text(r) and r.summary


def test_in_job_survives_a_client_that_cannot_be_built(monkeypatch):
    def no_auth(client):
        raise ValueError("default auth: cannot configure")

    monkeypatch.setattr(api, "_client", no_auth)
    r = diagnose(run_id=1, mode="in_job")
    assert r.limitations and r.run_id == 1


def test_in_job_compares_only_finished_tasks_and_excludes_itself():
    def tasks(i, s_load, s_xform, report_state="TERMINATED"):
        st = T0 + i * DAY
        return [
            task_dict("load", seconds=s_load, start=st),
            task_dict("transform", seconds=s_xform, start=st),
            task_dict("joblens_report", seconds=20, state=report_state, start=st),
        ]

    runs = [run_dict(i + 1, index=i, tasks=tasks(i, 600 + (i % 3) * 5, 600)) for i in range(8)]
    live = run_dict(
        TARGET_ID,
        index=8,
        life_cycle="RUNNING",
        result=None,
        tasks=tasks(8, 1500, 620, report_state="RUNNING"),
    )
    r = diagnose(
        run_id=TARGET_ID, client=FakeW(runs + [live]), mode="in_job", self_task_key="joblens_report"
    )
    names = {m.name for m in r.metrics}
    assert "wall_s" not in names and "tasks_total_s" in names
    assert not any("joblens_report" in n for n in names)
    assert r.status == "regressed"
    assert r.duration_s == pytest.approx(
        2120, abs=2
    ) and r.baseline_median_duration_s == pytest.approx(1210, abs=20)


def test_in_job_with_no_finished_task_says_so():
    live = run_dict(
        TARGET_ID,
        index=10,
        life_cycle="RUNNING",
        result=None,
        tasks=[task_dict("load", state="RUNNING", start=T0 + 10 * DAY)],
    )
    r = diagnose(run_id=TARGET_ID, client=FakeW(history(5) + [live]), mode="in_job")
    assert any("No task has finished" in x for x in r.limitations)


def test_adhoc_on_a_live_run_notes_it():
    live = run_dict(
        TARGET_ID,
        index=10,
        life_cycle="RUNNING",
        result=None,
        tasks=[task_dict("load", seconds=2400, start=T0 + 10 * DAY)],
    )
    r = diagnose(run_id=TARGET_ID, client=FakeW(history(8) + [live]))
    assert any("still in progress" in x for x in r.limitations)


def test_a_failing_enricher_is_isolated(monkeypatch):
    def bad(w, snap, cfg):
        raise TimeoutError("slow")

    monkeypatch.setattr(api, "ENRICHERS", [bad])
    r = diagnose(run_id=TARGET_ID, client=FakeW(world()))
    assert r.status == "regressed" and any("data source failed" in x for x in r.limitations)


def test_a_failing_rule_is_isolated(monkeypatch):
    def bad_rule(ctx):
        raise KeyError("x")

    monkeypatch.setattr(rules_pkg, "RULES", [bad_rule, *rules_pkg.RULES])
    r = diagnose(run_id=TARGET_ID, client=FakeW(world(commit="bbb222")))
    assert any("bad_rule" in x for x in r.limitations)
    assert r.suspects  # the other rules still ran


def test_run_without_git_source_or_tasks_does_not_break():
    runs = [run_dict(i + 1, index=i, commit=None, tasks=[]) for i in range(5)]
    runs.append(run_dict(TARGET_ID, index=5, commit=None, tasks=[], wall_s=2400))
    r = diagnose(run_id=TARGET_ID, client=FakeW(runs))
    assert r.status in {"regressed", "normal", "insufficient_history"}


def test_report_serialises_and_renders():
    r = diagnose(run_id=TARGET_ID, client=FakeW(world(commit="bbb222")))
    data = json.loads(r.to_json())
    assert data["status"] == "regressed" and data["suspects"][0]["rule"] == "code_change"
    text = render_text(r)
    assert "Slower than usual" in text and "Most likely cause" in text
    assert "What joblens could not check" in text
    assert render_text(r, show_all_metrics=True).count("\n") >= text.count("\n")


def test_config_precedence_explicit_over_configure_over_env(monkeypatch):
    monkeypatch.setenv("JOBLENS_BASELINE", "5")
    monkeypatch.setenv("JOBLENS_Z_THRESHOLD", "not-a-number")
    assert get_config().baseline == 5 and get_config().z_threshold == 3.0
    configure(baseline=7)
    assert get_config().baseline == 7
    assert get_config(baseline=3).baseline == 3
    with pytest.raises(TypeError):
        configure(nonsense=1)
