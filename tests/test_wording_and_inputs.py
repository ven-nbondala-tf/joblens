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
