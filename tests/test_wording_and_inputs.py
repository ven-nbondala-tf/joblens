"""Durations that round alike are shown to the second, and joblens's own tables are not inputs."""

from types import SimpleNamespace as NS

from joblens import fmt
from joblens.collectors.tables import discover_inputs
from joblens.models import RunSnapshot, TaskSnapshot


def test_pair_uses_seconds_when_minutes_would_match():
    assert fmt.seconds_pair(118, 128) == ("1 min 58 s", "2 min 8 s")


def test_pair_keeps_short_form_when_different():
    assert fmt.seconds_pair(3, 44) == ("3 s", "44 s")
    assert fmt.seconds_pair(None, 5) == ("n/a", "5 s")


def test_history_and_steps_tables_are_not_inputs():
    task = TaskSnapshot(
        task_key="r",
        params={"history_table": "a.b.joblens_runs", "x": "a.b.steps", "input_table": "a.b.orders"},
    )
    snap = RunSnapshot(run_id=1, tasks=[task])
    s = NS(
        inputs=None,
        cfg=NS(history_table="a.b.joblens_runs", steps_table="a.b.steps"),
    )
    tables, _ = discover_inputs(s, snap)
    assert [t.name for t in tables] == ["a.b.orders"]


def test_durations_under_ten_minutes_keep_their_seconds():
    assert fmt.seconds(76) == "1 min 16 s" and fmt.seconds(119) == "1 min 59 s"
    assert fmt.seconds(120) == "2 min" and fmt.seconds(59.4) == "59 s"
    assert fmt.seconds(1500) == "25 min" and fmt.seconds(9000) == "2.5 h"
    assert fmt.signed_seconds(-43) == "-43 s"


def test_large_increases_read_as_multiples():
    assert fmt.pct(57) == "+57%" and fmt.pct(299) == "+299%"
    assert fmt.pct(4491) == "46×"
    assert fmt.vs_usual(57) == "+57% vs the usual" and fmt.vs_usual(4491) == "46× the usual"


def test_new_statement_and_commit_are_connected_in_the_summary():
    from joblens.models import Suspect
    from joblens.narrate import summarize

    new = Suspect(
        "new_statement",
        "1 new SQL statement added 54 s",
        0.6,
        0.95,
        {"statements": [{"statement": "SELECT statement x", "after_s": 54.0}], "seconds_added": 54},
        [],
        "code",
    )
    code = Suspect(
        "code_change",
        "Code change in commit 22203d0",
        0.6,
        0.95,
        {"commit_before": "ab9e21e00000", "commit_after": "22203d0aaaaa"},
        [],
        "code",
    )
    text = summarize("regressed", 57.0, 119.0, 76.0, [new, code], [], False)
    assert "a SQL statement that earlier runs did not have, which added 54 s" in text
    assert "The Git commit also changed in this run (to 22203d0)" in text
    assert "Also possible" not in text


def test_parsed_source_skips_joblens_tables():
    import base64

    src = "df = spark.table('a.b.orders')\nspark.sql('select * from a.b.joblens_runs')"
    task = TaskSnapshot(task_key="r", source_path="/Repos/x/nb", task_type="notebook")
    snap = RunSnapshot(run_id=1, tasks=[task])
    w = NS(workspace=NS(export=lambda *a, **k: NS(content=base64.b64encode(src.encode()))))
    s = NS(inputs=None, w=w, cfg=NS(history_table="a.b.joblens_runs", steps_table=None))
    tables, _ = discover_inputs(s, snap)
    assert [t.name for t in tables] == ["a.b.orders"]


def test_python_import_of_a_dotted_module_is_not_a_table():
    from joblens.collectors.tables import parse_source

    assert parse_source("from joblens.notebook import run_report\nfrom a.b.c import d") == []
    assert parse_source("select * from a.b.orders") == ["a.b.orders"]


def test_summary_separates_the_run_time_from_the_difference():
    from joblens.narrate import summarize

    text = summarize("regressed", 57.0, 119.6, 76.0, [], [], False)
    assert "took 2 min, which is 44 s longer than the usual 1 min 16 s" in text


def test_small_values_and_mid_increases_stay_readable():
    assert fmt.seconds(0.34) == "under 1 s" and fmt.seconds(0) == "0 s"
    assert fmt.pct(311) == "+311%" and fmt.pct(1275) == "14×"
    assert fmt.plural(1, "run") == "1 run" and fmt.plural(10, "run") == "10 runs"


def test_step_cause_reads_as_a_sentence():
    from joblens.models import Suspect
    from joblens.narrate import summarize

    step = Suspect(
        "step_regression",
        "Step 'transform' went from 0 s to 1 min 3 s",
        0.9,
        0.8,
        {"steps": [{"step": "transform", "before_s": 0.34, "after_s": 63.0}]},
        [],
        "step",
    )
    text = summarize("regressed", 293.0, 110.0, 28.0, [step], [], False)
    assert "The most likely reason is the step 'transform', which went from under 1 s to" in text


def test_missing_cost_is_said_once():
    from joblens.models import CostInfo

    assert not CostInfo().label.lower().startswith("cost")


def test_sql_compute_is_not_a_headline_number_for_a_mostly_python_run():
    from joblens.api import _cost
    from joblens.models import RunSnapshot

    def snap(compute, wall):
        return RunSnapshot(run_id=1, wall_s=wall, extras={"queries.compute_s": compute})

    small = _cost(snap(2.0, 119.0), [snap(2.05, 59.0)] * 3)
    assert not small.representative and "outside SQL" in small.label
    big = _cost(snap(180.0, 120.0), [snap(4.0, 76.0)] * 3)
    assert big.representative and "outside SQL" not in big.label


def test_metric_table_does_not_repeat_or_mislabel_rows():
    from joblens.models import MetricDiff
    from joblens.report.explain import metric_rows

    ms = [
        MetricDiff(
            "input.bytes", "input", "numeric", "bytes", 10.0, None, 25.0, 150.0, flagged=True
        ),
        MetricDiff("input.table.a.b.c.bytes", "input", "numeric", "bytes", 10.0, None, 25.0, 150.0),
        MetricDiff("queue_total_s", "job", "numeric", "s", 0.0, None, 0.0, None),
        MetricDiff(
            "task.t.compute_kind", "task:t", "categorical", "", "serverless", None, "serverless"
        ),
    ]
    rows = {r.label: r.change for r in metric_rows(ms)}
    assert rows == {"Input size": "+150%", "Time in queue": "no change", "t: compute type": "same"}


def test_lower_first_keeps_acronyms_only():
    from joblens.narrate import _lower_first

    assert _lower_first("A SQL statement went up") == "a SQL statement went up"
    assert _lower_first("SQL time rose") == "SQL time rose"
    assert _lower_first("Input grew 50%") == "input grew 50%"
