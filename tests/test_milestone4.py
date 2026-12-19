"""Query history, statement fingerprints, compute-seconds and the statement rules."""

from types import SimpleNamespace as NS

from joblens import diagnose
from joblens.analysis.fingerprint import fingerprint, normalize

from .conftest import DAY, T0, FakeW, history, run_dict, task_dict

TARGET = 100


def test_fingerprint_ignores_literals_comments_case_and_lists():
    a = "SELECT * FROM main.s.t WHERE id IN (1,2,3) AND d = '2026-01-01' -- why\n"
    b = "select *   from MAIN.S.T where id in (4, 5, 6, 7, 8) and d='2027-12-31' /* x */;"
    assert fingerprint(a) == fingerprint(b)
    assert normalize(a) == "select*from main.s.t where id in(?)and d=?"
    assert fingerprint("select 1 from a") != fingerprint("select 1 from b")
    assert normalize("INSERT INTO t VALUES (1,'a'), (2,'b')") == "insert into t values(?)"
    assert fingerprint("select * from t_20260101") == fingerprint("select * from t_20260101")


def q(text, job_run_id, secs, task_secs=None, status="FINISHED", kind="SELECT"):
    return NS(
        query_text=text,
        statement_type=kind,
        status=NS(value=status),
        duration=int(secs * 1000),
        query_source=NS(job_info=NS(job_run_id=job_run_id, job_task_run_id=None)),
        metrics=NS(
            total_time_ms=int(secs * 1000),
            task_total_time_ms=int((task_secs if task_secs is not None else secs * 4) * 1000),
            read_bytes=1000,
        ),
    )


class W(FakeW):
    def __init__(self, runs, queries, fail=False):
        super().__init__(runs)
        calls = self.calls = []

        class QH:
            def list(self, filter_by=None, include_metrics=None, max_results=None, page_token=None):
                calls.append(filter_by)
                if fail:
                    raise PermissionError("denied")
                tr = filter_by.query_start_time_range
                return NS(
                    res=[x for x in queries if tr.start_time_ms <= x.t <= tr.end_time_ms],
                    has_next_page=False,
                    next_page_token=None,
                )

        self.query_history = QH()


def serverless_runs(extra_target_tasks=None, secs=2400):
    base = history(
        10,
        tasks_fn=lambda i, s: [task_dict("load", seconds=s, serverless=True, start=T0 + i * DAY)],
    )
    t = task_dict("load", seconds=secs, serverless=True, start=T0 + 10 * DAY)
    return base + [run_dict(TARGET, index=10, tasks=[t])]


def stamp(x, ms):
    x.t = ms + 5000
    return x


def build(target_stmts, baseline_stmts):
    """Queries for every baseline run (ids 1..10) and the target (100)."""
    out = []
    for i in range(10):
        for text, secs in baseline_stmts:
            out.append(stamp(q(text, i + 1, secs), T0 + i * DAY))
    for text, secs in target_stmts:
        out.append(stamp(q(text, TARGET, secs), T0 + 10 * DAY))
    return out


A = "select count(*) from main.s.orders where d = '2026-01-01'"
B = "merge into main.s.facts using main.s.stage on a.id = b.id"
NEW = "select * from main.s.brand_new_table"


def test_statement_regression_is_found_and_ranked():
    qs = build([(A, 60), (B, 900)], [(A, 60), (B, 300)])
    r = diagnose(run_id=TARGET, client=W(serverless_runs(), qs))
    top = r.suspects[0]
    assert top.rule == "statement_regression" and top.confidence >= 0.6
    assert (
        top.evidence["statements"][0]["before_s"] == 300
        and top.evidence["statements"][0]["after_s"] == 900
    )
    assert [s.status for s in r.statements] == ["regressed"]
    assert r.statements[0].detail["compute_s"] == 3600.0  # 4x task time
    assert r.cost.kind == "relative" and "compute" in r.cost.label


def test_new_statement_is_found():
    qs = build([(A, 60), (NEW, 800)], [(A, 60)])
    r = diagnose(run_id=TARGET, client=W(serverless_runs(), qs))
    assert "new_statement" in [s.rule for s in r.suspects]
    assert [s.status for s in r.statements] == ["new"]


def test_same_statements_unchanged_report_no_statement_suspect():
    qs = build([(A, 60)], [(A, 60)])
    r = diagnose(run_id=TARGET, client=W(serverless_runs(), qs))
    assert not {"statement_regression", "new_statement"} & {s.rule for s in r.suspects}
    assert r.statements == []


def test_preview_hides_sql_text_by_default_and_shows_normalized_when_asked():
    qs = build([(B, 900)], [(B, 300)])
    r = diagnose(run_id=TARGET, client=W(serverless_runs(), qs))
    assert "main.s.facts" not in r.statements[0].preview and "statement" in r.statements[0].preview
    r2 = diagnose(run_id=TARGET, client=W(serverless_runs(), qs), store_sql_text=True)
    assert r2.statements[0].preview.startswith("merge into main.s.facts")


def test_queries_of_other_runs_are_not_attributed():
    qs = build([(A, 60)], [(A, 60)])
    foreign = stamp(q(NEW, 999999, 900), T0 + 10 * DAY)
    r = diagnose(run_id=TARGET, client=W(serverless_runs(), qs + [foreign]))
    assert r.statements == []


def test_denied_query_history_is_a_limitation():
    r = diagnose(run_id=TARGET, client=W(serverless_runs(), [], fail=True))
    assert any("Could not read query history" in x for x in r.limitations)
    assert r.status == "regressed"


def test_no_linked_statements_is_a_limitation():
    r = diagnose(run_id=TARGET, client=W(serverless_runs(), []))
    assert any("no statement in the history" in x or "returned nothing" in x for x in r.limitations)


def test_classic_runs_skip_query_history():
    w = W(
        history(10)
        + [
            run_dict(TARGET, index=10, tasks=[task_dict("load", seconds=2400, start=T0 + 10 * DAY)])
        ],
        [],
    )
    diagnose(run_id=TARGET, client=w)
    assert w.calls == []


def test_performance_mode_change_rule():
    runs = serverless_runs()
    for r in runs[:10]:
        r["effective_performance_target"] = "PERFORMANCE_OPTIMIZED"
    runs[10]["effective_performance_target"] = "STANDARD"
    r = diagnose(run_id=TARGET, client=W(runs, []))
    s = next(x for x in r.suspects if x.rule == "performance_mode_change")
    assert s.evidence["switched_to_standard"] and "STANDARD" in s.title


def test_literals_never_survive_in_text_previews():
    from joblens.analysis.fingerprint import safe_preview

    secrets = [
        "select * from t where email = 'a\\'b@x.com' and k = \"tok-123\"",
        "select * from t where n = 'it''s secret'",
        "insert into t values ('pw123', \"pw456\")",
    ]
    for sql in secrets:
        p = safe_preview(sql)
        assert p is not None and not any(
            w in p for w in ("x.com", "tok-", "secret", "pw1", "pw4")
        ), p
    assert fingerprint(secrets[0]) == fingerprint(
        "select * from t where email = 'other' and k = \"zzz\""
    )
    assert safe_preview("select * from t where a = 'unterminated") is None
