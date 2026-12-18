from joblens.analysis.compare import Val, compare
from joblens.config import Config

CFG = Config()


def num(v, unit="s"):
    return {"m": Val(v, "job", "numeric", unit)}


def test_clear_regression_is_flagged():
    base = [num(x) for x in (1180, 1210, 1200, 1225, 1190)]
    (d,) = compare(num(3100), base, CFG)
    assert d.flagged and d.direction == "up"
    assert d.baseline == 1200 and round(d.pct_change) == 158


def test_flat_history_does_not_turn_noise_into_a_flag():
    base = [num(1200) for _ in range(8)]
    (d,) = compare(num(1230), base, CFG)  # +2.5% with MAD 0
    assert not d.flagged


def test_small_absolute_change_is_ignored_even_if_ratio_is_large():
    base = [num(2.0) for _ in range(6)]
    (d,) = compare(num(4.0), base, CFG)  # +100% but only 2 seconds
    assert not d.flagged


def test_decrease_is_flagged_as_down():
    base = [num(x) for x in (1200, 1210, 1190, 1205)]
    (d,) = compare(num(500), base, CFG)
    assert d.flagged and d.direction == "down"


def test_ratio_threshold_catches_change_when_history_is_noisy():
    base = [num(x) for x in (600, 1800, 900, 1500, 1200, 1100)]
    (d,) = compare(num(2000), base, CFG)
    assert d.flagged  # ratio ~1.7 against a median near 1150


def test_categorical_new_value_flagged_but_seen_value_is_not():
    t = {"c": Val("b", "job", "categorical")}
    base = [{"c": Val("a", "job", "categorical")}, {"c": Val("b", "job", "categorical")}]
    assert not compare(t, base, CFG)[0].flagged
    t2 = {"c": Val("z", "job", "categorical")}
    d = compare(t2, base, CFG)[0]
    assert d.flagged and d.direction == "changed"


def test_metric_without_baseline_value_is_skipped():
    assert compare(num(5), [{}], CFG) == []


def test_bytes_need_a_megabyte_to_count():
    base = [num(100_000, "bytes") for _ in range(5)]
    (d,) = compare(num(300_000, "bytes"), base, CFG)
    assert not d.flagged
