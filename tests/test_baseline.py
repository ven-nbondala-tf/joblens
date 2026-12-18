import pytest

from joblens.analysis.baseline import parse_duration, select_baseline
from joblens.collectors import jobs as jc

from .conftest import FakeW, history, run_dict


def target_of(w, rid):
    snap, _ = jc.get_run(w, rid)
    return snap


def test_baseline_is_previous_successful_runs_newest_first():
    runs = history(6)
    runs.append(run_dict(7, index=6, result="FAILED"))
    runs.append(run_dict(8, index=7, result="CANCELED"))
    runs.append(run_dict(9, index=8))  # the target
    runs.append(run_dict(10, index=9))  # newer than the target, must be ignored
    w = FakeW(runs)
    base, lim = select_baseline(w, target_of(w, 9), n=10)
    assert [b.run_id for b in base] == [6, 5, 4, 3, 2, 1]
    assert not any("fewer than 3" in x for x in lim)


def test_baseline_size_limit_and_low_history_note():
    w = FakeW(history(2) + [run_dict(3, index=2)])
    base, lim = select_baseline(w, target_of(w, 3), n=10)
    assert len(base) == 2 and any("fewer than 3" in x for x in lim)
    w = FakeW(history(8) + [run_dict(9, index=8)])
    base, _ = select_baseline(w, target_of(w, 9), n=4)
    assert len(base) == 4


def test_match_params_keeps_only_runs_with_same_parameters():
    runs = [run_dict(i + 1, index=i, params={"region": "eu" if i % 2 else "us"}) for i in range(8)]
    runs.append(run_dict(9, index=8, params={"region": "us"}))
    w = FakeW(runs)
    base, _ = select_baseline(w, target_of(w, 9), n=10, match_params=True)
    assert base and all(b.job_params == {"region": "us"} for b in base)


def test_since_filters_by_age():
    w = FakeW(history(3) + [run_dict(4, index=3)])
    base, lim = select_baseline(w, target_of(w, 4), n=10, since="14d")
    assert base == []  # the fixture dates are years old
    base, lim = select_baseline(w, target_of(w, 4), n=10, since="bogus")
    assert any("Bad duration" in x for x in lim)


def test_parse_duration():
    assert parse_duration("90m") == 5400 and parse_duration("2d") == 2 * 86400
    with pytest.raises(ValueError):
        parse_duration("soon")


def test_list_failure_becomes_a_limitation():
    w = FakeW(history(3) + [run_dict(4, index=3)])
    target = target_of(w, 4)
    w.jobs.deny = {"list_runs"}
    base, lim = select_baseline(w, target, n=5)
    assert base == [] and any("Could not list runs" in x for x in lim)
