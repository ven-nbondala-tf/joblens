"""Billing, Spark event logs (skew and spill) and verified LLM narration."""

import gzip
import io
import json
from types import SimpleNamespace as NS

import pytest

from joblens import diagnose
from joblens.collectors import eventlogs
from joblens.collectors.eventlogs import parse_event_log, read_cluster_log
from joblens.narrate_llm import check, facts, unverified_numbers

from .conftest import DAY, T0, FakeW, history, run_dict, task_dict

TARGET = 100
MIB = 1024**2


def runs(**task_kw):
    t = task_dict("load", seconds=2400, start=T0 + 10 * DAY, **task_kw)
    return history(10) + [run_dict(TARGET, index=10, tasks=[t])]


# --------------------------------------------------------------------- billing


class BSpark:
    """Answers the billing query per run id. `rows` maps run id -> (dbus, usd, priced, n)."""

    def __init__(self, rows, fail=False):
        self.rows, self.fail, self.queries = rows, fail, []

    def sql(self, q):
        self.queries.append(q)
        if self.fail:
            raise PermissionError("no access to system tables")
        if "list_prices" not in q:
            return NS(collect=lambda: [])
        ids = [
            int(x.strip().strip("'"))
            for x in q.split("job_run_id IN (")[1].split(")")[0].split(",")
        ]
        out = []
        for rid in ids:
            dbus, usd, priced, n = self.rows.get(rid, (None, None, 0, 0))
            if n:  # a run with no usage has no row, like GROUP BY
                out.append(
                    {"job_run_id": str(rid), "dbus": dbus, "usd": usd, "priced": priced, "n": n}
                )
        return NS(collect=lambda: out)


def billed(target_usd=20.0, base_usd=10.0):
    rows = {i + 1: (100.0, base_usd + i % 2, 5, 5) for i in range(10)}
    rows[TARGET] = (200.0, target_usd, 5, 5)
    return rows


def test_billed_cost_is_exact_and_compared_with_history():
    r = diagnose(
        run_id=TARGET,
        client=FakeW(runs()),
        spark=BSpark(billed()),
        billing_view="system.billing.usage",
    )
    assert r.cost.kind == "exact" and r.cost.unit == "USD" and r.cost.value == 20.0
    assert "list price" in r.cost.label and "Excludes discounts" in r.cost.label
    assert 80 < r.cost.pct_change < 120


def test_billing_query_is_scoped_to_the_run_and_the_view():
    sp = BSpark(billed())
    diagnose(run_id=TARGET, client=FakeW(runs()), spark=sp, billing_view="main.fin.usage_v")
    assert len([x for x in sp.queries if "list_prices" in x]) == 1  # one query for all runs
    q = next(x for x in sp.queries if "list_prices" in x and "'100'" in x)
    assert "`main`.`fin`.`usage_v`" in q and "`system`.`billing`.`list_prices`" in q


def test_billing_lag_and_partial_prices_are_limitations():
    rows = billed()
    rows[TARGET] = (None, None, 0, 0)
    r = diagnose(run_id=TARGET, client=FakeW(runs()), spark=BSpark(rows), billing_view="v.w.x")
    assert r.cost.kind == "relative" and any("lag by several hours" in x for x in r.limitations)
    rows[TARGET] = (200.0, 15.0, 3, 5)
    r = diagnose(run_id=TARGET, client=FakeW(runs()), spark=BSpark(rows), billing_view="v.w.x")
    assert r.cost.kind == "exact" and any("lower bound" in x for x in r.limitations)


def test_billing_is_off_by_default_and_failures_degrade():
    sp = BSpark(billed())
    diagnose(run_id=TARGET, client=FakeW(runs()), spark=sp)
    assert not any("list_prices" in q for q in sp.queries)
    r = diagnose(
        run_id=TARGET, client=FakeW(runs()), spark=BSpark({}, fail=True), billing_view="a.b.c"
    )
    assert any("Could not read billing data" in x for x in r.limitations) and r.cost.kind != "exact"
    r = diagnose(run_id=TARGET, client=FakeW(runs()), spark=BSpark({}), billing_view="x; drop")
    assert any("not a valid table name" in x for x in r.limitations)


# ----------------------------------------------------------------- event logs


def ev(stage, launch, ms, mem=0, disk=0, failed=False):
    return json.dumps(
        {
            "Event": "SparkListenerTaskEnd",
            "Stage ID": stage,
            "Task Info": {"Launch Time": launch, "Finish Time": launch + ms, "Failed": failed},
            "Task Metrics": {"Memory Bytes Spilled": mem, "Disk Bytes Spilled": disk},
        }
    )


def stage(stage_id, base, n=20, typical=2000, slow=None, **kw):
    durs = [typical] * (n - 1) + [slow or typical]
    return [ev(stage_id, base + i, d, **kw) for i, d in enumerate(durs)]


def test_parse_finds_skew_in_the_costliest_stage_and_sums_spill():
    lines = stage(1, 1000, typical=2000, slow=4000) + stage(
        2, 1000, typical=1000, slow=61000, disk=MIB
    )
    out = parse_event_log(lines)
    assert out["spark.skew_ratio"] == 61.0 and out["spark.straggler_s"] == 60.0
    assert out["spark.disk_spill_bytes"] == 20 * MIB


def test_parse_ignores_small_fast_failed_and_out_of_window_tasks():
    assert parse_event_log(stage(1, 1000, n=5, slow=90000))["spark.disk_spill_bytes"] == 0
    assert "spark.skew_ratio" not in parse_event_log(stage(1, 1000, n=5, slow=90000))
    assert "spark.skew_ratio" not in parse_event_log(stage(1, 1000, typical=100, slow=9000))
    assert parse_event_log([ev(1, 1000, 50, failed=True)]) == {}
    lines = stage(1, 1000, slow=60000)
    assert parse_event_log(lines, window=(10**9, 2 * 10**9)) == {}
    assert parse_event_log(["not json", '{"Event": "SparkListenerTaskEnd"', ""]) == {}


class Files:
    """A Volumes tree: path -> bytes. Directories are implied."""

    def __init__(self, tree):
        self.tree = tree
        self.opened = []

    def list_directory_contents(self, path):
        path = path.rstrip("/") + "/"
        seen = {}
        for p, data in self.tree.items():
            if p.startswith(path):
                head = p[len(path) :].split("/", 1)
                full = path + head[0]
                seen[full] = (len(head) > 1, len(data))
        if not seen:
            raise FileNotFoundError(path)
        return [
            NS(path=p, is_directory=d, file_size=s, name=p.rsplit("/", 1)[-1])
            for p, (d, s) in seen.items()
        ]

    def download(self, path):
        self.opened.append(path)
        stream = io.BytesIO(self.tree[path])
        stream.__enter__ = lambda: stream  # supports `with`
        return NS(contents=stream)


def log_tree(dest, cid, *chunks, gz=False):
    tree = {}
    for i, lines in enumerate(chunks):
        data = ("\n".join(lines) + "\n").encode()
        name = f"eventlog-{i}" + (".gz" if gz else "")
        tree[f"{dest}/{cid}/eventlog/{cid}/ctx1/{name}"] = gzip.compress(data) if gz else data
    return tree


def test_read_cluster_log_across_rotated_gzip_files():
    tree = log_tree(
        "/Volumes/c/s/logs", "cl-1", stage(1, 5000, slow=60000), stage(2, 5000), gz=True
    )
    w = NS(files=Files(tree))
    out, lim = read_cluster_log(w, "/Volumes/c/s/logs", "cl-1", None)
    assert out["spark.straggler_s"] == 58.0 and lim == []
    assert len(w.files.opened) == 2


def test_read_cluster_log_missing_and_over_cap(monkeypatch):
    out, lim = read_cluster_log(
        NS(files=Files({"/Volumes/x/y": b"1"})), "/Volumes/c/s/l", "cl", None
    )
    assert out == {} and "No Spark event log found" in lim[0]
    tree = log_tree("/Volumes/c/s/l", "cl", stage(1, 5000, slow=60000))
    monkeypatch.setattr(eventlogs, "MAX_BYTES", 10)
    out, lim = read_cluster_log(NS(files=Files(tree)), "/Volumes/c/s/l", "cl", None)
    assert out == {} and any("larger than the read limit" in x for x in lim)


def skew_world(target_lines, base_lines):
    """Logs for cluster cl-load. Every run shares that cluster id, so tasks are told apart by time."""
    tree = {}
    lines = list(target_lines)
    for i in range(10):
        lines += base_lines(T0 + i * DAY)
    tree.update(log_tree("/Volumes/c/s/logs", "cl-load", lines))
    base = history(
        10,
        tasks_fn=lambda i, sec: [
            task_dict("load", seconds=sec, start=T0 + i * DAY, log_dest="/Volumes/c/s/logs")
        ],
    )
    t = task_dict("load", seconds=2400, start=T0 + 10 * DAY, log_dest="/Volumes/c/s/logs")
    w = FakeW(base + [run_dict(TARGET, index=10, tasks=[t])])
    w.files = Files(tree)
    return w


def test_data_skew_rule_end_to_end():
    target = stage(1, T0 + 10 * DAY + 60_000, typical=2000, slow=120_000)
    w = skew_world(target, lambda t: stage(1, t + 60_000, typical=2000, slow=3000))
    r = diagnose(run_id=TARGET, client=w)
    s = next(x for x in r.suspects if x.rule == "data_skew")
    assert "60 times" in s.title and s.evidence["straggler_s"]["after"] == 118.0
    assert s.explained_share and s.confidence >= 0.5


def test_spill_rule_from_event_logs_and_from_query_history():
    target = stage(1, T0 + 10 * DAY + 60_000, disk=60 * MIB)
    w = skew_world(target, lambda t: stage(1, t + 60_000, disk=1 * MIB))
    r = diagnose(run_id=TARGET, client=w)
    assert "spill" in [s.rule for s in r.suspects]
    # query history path (serverless): spill_bytes on statements
    from .test_statements import W, build, serverless_runs

    qs = build([("select 1 from a", 60)], [("select 1 from a", 60)])
    for q in qs:
        q.metrics.spill_to_disk_bytes = (
            900 if q.query_source.job_info.job_run_id == TARGET else 1
        ) * MIB
    r = diagnose(run_id=TARGET, client=W(serverless_runs(), qs))
    s = next(x for x in r.suspects if x.rule == "spill")
    assert "disk spill (SQL statements)" in s.evidence


def test_no_log_destination_means_no_event_log_work_and_no_noise():
    w = FakeW(runs())
    r = diagnose(run_id=TARGET, client=w)
    assert not any("event log" in x.lower() for x in r.limitations)
    assert not {"data_skew", "spill"} & {s.rule for s in r.suspects}


def test_unreadable_event_logs_are_a_limitation():
    w = FakeW(runs(log_dest="/Volumes/c/s/logs"))

    class Boom:
        def list_directory_contents(self, p):
            raise RuntimeError("x")

    w.files = Boom()
    r = diagnose(run_id=TARGET, client=w)
    assert r.status == "regressed" and any("No Spark event log found" in x for x in r.limitations)


# ------------------------------------------------------------------------- LLM


class Serving:
    def __init__(self, answer=None, error=None, delay=0.0):
        self.answer, self.error, self.delay, self.calls = answer, error, delay, []

    def query(self, name, messages, max_tokens, temperature):
        import time

        self.calls.append((name, messages, temperature))
        time.sleep(self.delay)
        if self.error:
            raise self.error
        return NS(
            choices=[
                NS(
                    message=NS(
                        content=self.answer(self.calls) if callable(self.answer) else self.answer
                    )
                )
            ]
        )


def with_llm(answer=None, **kw):
    w = FakeW(runs(spark_version="16.4.x-scala2.12"))
    w.serving_endpoints = Serving(answer, **kw)
    return w


GOOD = (
    "This run took 40 min against a usual 20 min. The most likely cause is that the "
    "Databricks Runtime changed, with confidence 60%."
)


def test_verified_model_summary_replaces_the_template():
    w = with_llm(GOOD)
    r = diagnose(run_id=TARGET, client=w, llm_endpoint="my-endpoint")
    assert r.summary == GOOD and r.narration == "llm"
    assert w.serving_endpoints.calls[0][0] == "my-endpoint"
    assert w.serving_endpoints.calls[0][2] == 0.0
    assert "language model" in r.to_html()


def test_summary_with_an_invented_number_is_discarded():
    w = with_llm("The run took 40 min against 25 min usually, mostly because of the runtime.")
    r = diagnose(run_id=TARGET, client=w, llm_endpoint="e")
    assert r.narration == "template" and r.summary.startswith("This run took 40 min")
    assert any("not in the analysis (25)" in x for x in r.limitations)


@pytest.mark.parametrize(
    "answer,why",
    [
        ("", "empty"),
        ("x" * 800, "too long"),
        ("See https://evil.example for 40 min details", "link"),
        ("The run took 40 min. Click [here](http://x).", "link"),
        ("Run `rm -rf` took 40 min", "link or code"),
    ],
)
def test_unsafe_or_unusable_answers_are_discarded(answer, why):
    r = diagnose(run_id=TARGET, client=with_llm(answer), llm_endpoint="e")
    assert r.narration == "template" and any(why in x for x in r.limitations)


def test_endpoint_errors_and_timeouts_fall_back(monkeypatch):
    r = diagnose(run_id=TARGET, client=with_llm(error=PermissionError("no")), llm_endpoint="e")
    assert r.narration == "template" and any(
        "call failed (PermissionError)" in x for x in r.limitations
    )
    import joblens.narrate_llm as nl

    monkeypatch.setattr(nl, "TIMEOUT_S", 0.05)
    r = diagnose(run_id=TARGET, client=with_llm(GOOD, delay=0.5), llm_endpoint="e")
    assert r.narration == "template" and any("did not answer" in x for x in r.limitations)


def test_llm_is_off_unless_configured_and_skipped_without_history():
    w = with_llm(GOOD)
    diagnose(run_id=TARGET, client=w)
    assert w.serving_endpoints.calls == []
    w2 = FakeW([run_dict(TARGET, index=10)])
    w2.serving_endpoints = Serving(GOOD)
    diagnose(run_id=TARGET, client=w2, llm_endpoint="e")
    assert w2.serving_endpoints.calls == []


def test_only_analysis_facts_are_sent_to_the_model():
    w = with_llm(GOOD)
    r = diagnose(run_id=TARGET, client=w, llm_endpoint="e", store_sql_text=True)
    sent = " ".join(m.content for m in w.serving_endpoints.calls[0][1])
    assert (
        r.job_name == "nightly"
        and "nightly" not in sent
        and str(TARGET) not in sent.replace("100%", "")
    )
    assert "example.cloud.databricks.com" not in sent
    f = facts(r)
    assert set(f) <= {"status", "headline", "compute", "template_summary", "suspects", "cost"}


def test_number_checker_tolerates_formatting_but_not_new_values():
    allowed = "usual 1,200 s and +102% with 4 workers, 85%"
    assert unverified_numbers("It rose 102% from 1200 s, with 4 workers.", allowed) == []
    assert unverified_numbers("It rose 103%", allowed) == ["103"]
    assert check("Plain sentence with no digits.", allowed) is None


def test_decompressed_size_cap_stops_a_gzip_bomb(monkeypatch):
    lines = stage(1, 5000, n=2000, slow=60000)  # compresses well, expands to far more
    tree = log_tree("/Volumes/c/s/l", "cl", lines, gz=True)
    compressed = len(next(iter(tree.values())))
    monkeypatch.setattr(eventlogs, "MAX_DECOMPRESSED", compressed * 3)
    out, lim = read_cluster_log(NS(files=Files(tree)), "/Volumes/c/s/l", "cl", None)
    assert any("once decompressed" in x for x in lim)
    assert out == {} or out["spark.disk_spill_bytes"] == 0


def test_oversized_line_is_skipped_not_held(monkeypatch):
    monkeypatch.setattr(eventlogs, "MAX_LINE", 200)
    huge = '{"Event": "SparkListenerTaskEnd", "pad": "' + "x" * 5000 + '"}'
    tree = log_tree("/Volumes/c/s/l", "cl", [huge, *stage(1, 5000, slow=60000)])
    out, lim = read_cluster_log(NS(files=Files(tree)), "/Volumes/c/s/l", "cl", None)
    assert out["spark.straggler_s"] == 58.0 and lim == []


def test_billing_query_is_limited_to_the_run_dates():
    from joblens.collectors.billing import _query

    q = _query("system.billing.usage", [1, 2], (86_400_000, 2 * 86_400_000))
    assert "u.usage_date BETWEEN to_date(timestamp_millis(86400000))" in q
    assert "date_add(to_date(timestamp_millis(172800000)), 1)" in q
    assert "usage_date" not in _query("system.billing.usage", [1])
