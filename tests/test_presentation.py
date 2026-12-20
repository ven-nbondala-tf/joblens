"""How reports read: labels, grouping, confidence words and the summary wording."""

from joblens import diagnose, fmt
from joblens.models import MetricDiff, Suspect
from joblens.report.explain import confidence_line, evidence_rows, metric_rows

from .conftest import DAY, T0, FakeW, history, run_dict, task_dict

TARGET = 100


def test_metric_labels_are_readable():
    assert fmt.metric_label("wall_s") == "Run duration"
    assert fmt.metric_label("task.load.duration_s") == "load: duration"
    assert fmt.metric_label("task.etl.v2.workers") == "etl.v2: workers"
    assert fmt.metric_label("input.table.main.s.t.bytes") == "main.s.t: input size"
    assert fmt.metric_label("something.new") == "something.new"


def test_numbers_keep_a_decimal_when_small():
    assert fmt.number(6.62) == "6.6" and fmt.number(3.0) == "3" and fmt.number(12345.6) == "12,346"
    assert fmt.short_sha("4e1c2a9f0b7d") == "4e1c2a9" and fmt.short_sha("main") == "main"
    assert fmt.times(2400, 1200) == "2.0\u00d7" and fmt.times(1210, 1200) == ""


def test_confidence_is_given_in_words():
    s = Suspect("x", "t", 0.85, 0.95, {}, [], "code")
    assert confidence_line(s) == "High confidence \u00b7 accounts for nearly all of the slowdown"
    s.confidence, s.explained_share = 0.55, None
    assert confidence_line(s) == "Medium confidence"
    s.confidence, s.explained_share = 0.3, 0.4
    assert confidence_line(s).startswith("Low confidence \u00b7 accounts for about half")


def test_same_setting_change_on_many_tasks_is_one_row():
    ms = [
        MetricDiff(f"task.{k}.workers", f"task:{k}", "categorical", "", "fixed 8", None, "fixed 4")
        for k in ("a", "b", "c")
    ] + [MetricDiff("wall_s", "job", "numeric", "s", 1200.0, None, 2400.0, 100.0)]
    rows = metric_rows(ms)
    assert [r.label for r in rows] == ["Run duration", "Workers (3 tasks)"]
    assert rows[1].usual == "fixed 8" and rows[1].change == "changed"


def test_new_metric_from_zero_says_new():
    m = MetricDiff("queries.spill_bytes", "job", "numeric", "bytes", 0.0, None, 2.0 * 1024**3)
    assert metric_rows([m])[0].change == "new"


def test_evidence_hides_internal_fields_and_shortens_commits():
    s = Suspect(
        "code_change",
        "t",
        0.85,
        1.0,
        {
            "commit_before": "4e1c2a9f0b7d",
            "commit_after": "b93d07e51c44",
            "latest_baseline_commit": "4e1c2a9f0b7d",
            "diff_url": "https://github.com/a/b/compare/x...y",
            "regressed_tasks": {"load": 1445.0},
            "note": "n",
        },
        [],
        "code",
    )
    rows = evidence_rows(s)
    assert rows[0].value == "4e1c2a9 \u2192 b93d07e" and rows[0].url
    assert [r.label for r in rows] == ["Commit", "Task load"] and rows[1].value == "+24 min"


def test_summary_reads_like_a_sentence():
    t = task_dict("load", seconds=2400, start=T0 + 10 * DAY)
    r = diagnose(
        run_id=TARGET,
        client=FakeW(history(10) + [run_dict(TARGET, index=10, tasks=[t], commit="bbb222")]),
    )
    assert r.summary.startswith(
        "This run took 40 min, which is 20 min longer than the usual 20 min."
    )
    assert "The most likely reason is a code change: task load became 20 min slower" in r.summary
    assert "confidence" not in r.summary and "%" not in r.summary.split(".")[1]
    assert r.headline == "40 min instead of the usual 20 min (+100%)"


def test_cost_label_for_node_hours_is_plain():
    t = task_dict("load", seconds=2400, start=T0 + 10 * DAY)
    r = diagnose(run_id=TARGET, client=FakeW(history(10) + [run_dict(TARGET, index=10, tasks=[t])]))
    assert r.cost.label.startswith("3.3 node-hours (+100% vs the usual)")


def test_older_sdk_without_resolved_values_still_reads_runs():
    w = FakeW(history(10) + [run_dict(TARGET, index=10)])
    real = w.jobs.get_run

    def old_get_run(run_id, **kw):
        if kw:
            raise TypeError("unexpected keyword argument 'include_resolved_values'")
        return real(run_id)

    w.jobs.get_run = old_get_run
    assert len(diagnose(run_id=TARGET, client=w).baseline_run_ids) == 10
