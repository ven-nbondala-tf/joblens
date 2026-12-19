"""Table statistics, cluster events, cost and the three new rules."""

from datetime import datetime, timezone
from types import SimpleNamespace as NS

from joblens import diagnose
from joblens.collectors import tables
from joblens.collectors.clusters import avg_workers, summarize_events
from joblens.models import TaskSnapshot

from .conftest import DAY, T0, FakeW, history, run_dict, task_dict

TARGET = 100
GIB = 1024**3


def dt(ms):
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc)


# ------------------------------------------------------------------ fake spark


class Rows:
    def __init__(self, rows):
        self.rows = rows

    def collect(self):
        return self.rows


class FakeSpark:
    """DESCRIBE HISTORY / DESCRIBE DETAIL for one table. Version k is written an hour before run k."""

    def __init__(self, adds, deny=False):
        self.adds, self.deny, self.queries = adds, deny, []  # adds: [(files, bytes)] per version

    def sql(self, q):
        self.queries.append(q)
        if self.deny:
            raise PermissionError("no SELECT")
        if q.startswith("DESCRIBE HISTORY"):
            return Rows(
                [
                    {
                        "version": k,
                        "timestamp": dt(T0 + k * DAY - 3600_000),
                        "operation": "WRITE",
                        "operationParameters": {"mode": "Append"},
                        "operationMetrics": {
                            "numAddedFiles": str(f),
                            "numAddedBytes": str(b),
                            "numOutputRows": "1000",
                        },
                    }
                    for k, (f, b) in enumerate(self.adds)
                ]
            )
        return Rows(
            [
                {
                    "numFiles": sum(f for f, _ in self.adds),
                    "sizeInBytes": sum(b for _, b in self.adds),
                }
            ]
        )


class W(FakeW):
    def __init__(self, runs, events=None):
        super().__init__(runs)
        self._events = events or []
        outer = self

        class Clusters:
            def events(self, cluster_id, start_time=None, end_time=None, **kw):
                return iter(e for e in outer._events if start_time <= e.timestamp <= end_time)

        self.clusters = Clusters()
        self.workspace = NS(export=lambda *a, **k: (_ for _ in ()).throw(PermissionError("no")))


def slow_target(**kw):
    t = task_dict("load", seconds=2400, start=T0 + 10 * DAY, **kw)
    return run_dict(TARGET, index=10, tasks=[t])


# ----------------------------------------------------------------- source parsing


def test_parse_source_finds_qualified_tables_only():
    src = (
        "-- from fake.ignored.t\nSELECT * FROM main.sales.orders o JOIN `main`.`dim`.`cust` c\n"
        "df = spark.read.table('main.raw.events')\nselect * from local_view"
    )
    assert tables.parse_source(src) == ["main.sales.orders", "main.dim.cust", "main.raw.events"]


def test_table_name_validation():
    assert tables.valid_table_name("main.sales.orders")
    assert not tables.valid_table_name("x; drop table y")
    assert not tables.valid_table_name("orders")


def test_history_reconstruction_per_run():
    adds = [(100, GIB)] + [(10, GIB)] * 9 + [(400, GIB // 10)]
    spark = FakeSpark(adds)
    h = tables.fetch_history(spark, "main.s.t")
    files, size = sum(f for f, _ in adds), sum(b for _, b in adds)
    got, exact = tables.stats_at(h, T0 + 10 * DAY)
    assert got["files"] == files and got["bytes"] == size and exact
    got5, _ = tables.stats_at(h, T0 + 5 * DAY)
    assert got5["files"] == 100 + 50  # versions 0..5
    assert tables.stats_at(h, T0 - 5 * DAY) is None  # before the table existed in history
    assert "`main`.`s`.`t`" in spark.queries[0]


# ------------------------------------------------------------- end to end rules


def test_small_files_rule_from_table_history():
    adds = [(100, GIB)] + [(10, GIB // 10)] * 9 + [(400, GIB // 100)]
    w = W(history(10) + [slow_target()])
    r = diagnose(run_id=TARGET, client=w, inputs=["main.s.t"], spark=FakeSpark(adds))
    rules = [s.rule for s in r.suspects]
    assert "small_files" in rules
    s = next(x for x in r.suspects if x.rule == "small_files")
    assert "more files" in s.title and "OPTIMIZE" in s.fixes[0]
    assert any(m.name == "input.files" and m.flagged for m in r.metrics)


def test_input_discovery_failures_are_limitations_not_errors():
    w = W(history(10) + [slow_target()])
    r = diagnose(run_id=TARGET, client=w, inputs=["main.s.t"], spark=FakeSpark([(1, 1)], deny=True))
    assert any("Could not read the history of table main.s.t" in x for x in r.limitations)
    assert r.status == "regressed"
    r2 = diagnose(run_id=TARGET, client=w)  # nothing to find the inputs from
    assert any("No input tables found" in x for x in r2.limitations)
    r3 = diagnose(run_id=TARGET, client=w, inputs=["bad name;"], spark=FakeSpark([]))
    assert any("Ignored input" in x for x in r3.limitations)


def test_runtime_change_rule():
    runs = history(10) + [
        run_dict(
            TARGET,
            index=10,
            tasks=[
                task_dict(
                    "load", seconds=2400, start=T0 + 10 * DAY, spark_version="16.4.x-scala2.12"
                )
            ],
        )
    ]
    r = diagnose(run_id=TARGET, client=W(runs))
    s = next(x for x in r.suspects if x.rule == "runtime_change")
    assert "15.4" in s.title and "16.4" in s.title


def _node_lost(ts, spot=True):
    return NS(
        type=NS(value="NODES_LOST"),
        timestamp=ts,
        details=NS(
            reason=NS(
                code=NS(value="INSTANCE_UNREACHABLE"),
                type=None,
                parameters={"info": "spot instance preempted" if spot else "unreachable"},
            )
        ),
    )


def test_spot_instability_rule_from_cluster_events():
    start = T0 + 10 * DAY
    events = [_node_lost(start + 60_000), _node_lost(start + 120_000), _node_lost(start + 300_000)]
    r = diagnose(run_id=TARGET, client=W(history(10) + [slow_target()], events))
    s = next(x for x in r.suspects if x.rule == "spot_instability")
    assert s.evidence["spot preemptions"]["after"] == 3 and s.evidence["nodes lost"]["after"] == 3


def test_event_summary_and_time_weighted_workers():
    def resize(ts, n):
        return NS(type=NS(value="RESIZING"), timestamp=ts, details=NS(target_num_workers=n))

    c, steps = summarize_events([_node_lost(10), resize(1000, 8), resize(3000, 4)])
    assert c["nodes_lost"] == 1 and c["spot_preemptions"] == 1 and steps == [(1000, 8), (3000, 4)]
    t = TaskSnapshot(
        task_key="a",
        start_ms=0,
        end_ms=4000,
        duration_s=4.0,
        compute={"workers": "fixed 4"},
        compute_kind="classic",
    )
    # 4 workers for 1s, 8 for 2s, 4 for 1s
    assert avg_workers(t, steps) == (4 * 1000 + 8 * 2000 + 4 * 1000) / 4000


def test_no_events_means_no_spot_suspect_and_no_crash():
    r = diagnose(run_id=TARGET, client=W(history(10) + [slow_target()]))
    assert "spot_instability" not in [s.rule for s in r.suspects]


# ------------------------------------------------------------------------- cost


def test_relative_cost_without_rates():
    r = diagnose(run_id=TARGET, client=W(history(10) + [slow_target()]))
    assert r.cost.kind == "relative" and "node-hours" in r.cost.label
    assert r.cost.pct_change and 80 < r.cost.pct_change < 120  # runtime doubled, same size


def test_estimated_cost_with_rates_file(tmp_path):
    f = tmp_path / "rates.yaml"
    f.write_text("node_types:\n  i3.xlarge: 0.5\n")
    r = diagnose(run_id=TARGET, client=W(history(10) + [slow_target()]), rates_file=str(f))
    assert r.cost.kind == "estimated" and r.cost.unit == "USD" and "not a bill" in r.cost.label
    # 5 nodes (4 workers + driver) x 40 min x $0.5/h
    assert abs(r.cost.value - 5 * (2400 / 3600) * 0.5) < 0.01


def test_missing_price_and_bad_rates_file_degrade_gracefully(tmp_path):
    f = tmp_path / "rates.yaml"
    f.write_text("node_types:\n  m5.large: 0.1\n")
    r = diagnose(run_id=TARGET, client=W(history(10) + [slow_target()]), rates_file=str(f))
    assert r.cost.kind == "relative" and any("no price" in x for x in r.limitations)
    r2 = diagnose(
        run_id=TARGET, client=W(history(10) + [slow_target()]), rates_file=str(tmp_path / "no.yaml")
    )
    assert r2.cost.kind == "relative" and any("rates file" in x for x in r2.limitations)


def test_serverless_run_has_no_cost_yet():
    runs = history(
        10,
        tasks_fn=lambda i, s: [task_dict("load", seconds=s, serverless=True, start=T0 + i * DAY)],
    )
    t = task_dict("load", seconds=2400, serverless=True, start=T0 + 10 * DAY)
    r = diagnose(run_id=TARGET, client=W(runs + [run_dict(TARGET, index=10, tasks=[t])]))
    assert r.cost.kind == "none"


def test_collectors_can_be_turned_off():
    r = diagnose(run_id=TARGET, client=W(history(10) + [slow_target()]), collectors=False)
    assert r.cost.kind == "none" and r.status == "regressed"
