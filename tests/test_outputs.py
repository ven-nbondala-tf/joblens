"""HTML card, Markdown, save(), notify(), show() and the notebook helper."""

import http.server
import json
import re
import threading
from contextlib import contextmanager

import pytest

from joblens import context, diagnose
from joblens.errors import SlowerThanThreshold
from joblens.notebook import run_report
from joblens.report.notify import send
from joblens.report.save import COLUMNS, DDL, history_row

from .conftest import DAY, T0, FakeW, history, run_dict, task_dict

TARGET_ID = 100


def regressed(commit="bbb222", **kw):
    t = task_dict("load", seconds=2400, start=T0 + 10 * DAY)
    w = FakeW(history(10) + [run_dict(TARGET_ID, index=10, tasks=[t], commit=commit, **kw)])
    return diagnose(run_id=TARGET_ID, client=w), w


def normal():
    t = task_dict("load", seconds=1210, start=T0 + 10 * DAY)
    return diagnose(
        run_id=TARGET_ID, client=FakeW(history(10) + [run_dict(TARGET_ID, index=10, tasks=[t])])
    )


# --------------------------------------------------------------------------- HTML


def test_html_card_content():
    r, _ = regressed()
    html = r.to_html()
    assert "Slower than usual" in html and r.headline in html
    assert "Code change in commit" in html and "Next steps" in html
    assert 'href="https://github.com/acme/etl/compare/aaa111...bbb222"' in html
    assert "<details" in html and "compared metrics" in html
    assert "What joblens could not check" in html and "Cost" in html


def test_html_escapes_everything_and_blocks_script_urls():
    r, _ = regressed()
    r.job_name = "<script>alert(1)</script>"
    r.summary = '<img src=x onerror="steal()"> & more'
    r.limitations = ["<b>bold</b>"]
    r.run_page_url = "javascript:alert(1)"
    r.suspects[0].title = "<i>t</i>"
    r.suspects[0].evidence["diff_url"] = "javascript:alert(2)"
    html = r.to_html()
    assert "<script" not in html and "<img" not in html and "<b>bold" not in html
    assert "&lt;script&gt;" in html and "&amp; more" in html
    assert "javascript:" not in html.replace(
        "javascript:alert(2)</li>", ""
    )  # shown as text, never an href
    assert 'href="javascript' not in html


def test_html_has_no_external_resources_and_theme_neutral_css():
    html = regressed()[0].to_html()
    assert (
        "<script" not in html
        and " src=" not in html
        and "@import" not in html
        and "url(" not in html
    )
    assert "color:inherit" in html and "rgba(128,128,128" in html
    assert "background:#fff" not in html.lower() and "background:white" not in html.lower()


def test_html_renders_with_no_suspects_metrics_or_baseline():
    r = diagnose(run_id=TARGET_ID, client=FakeW([run_dict(TARGET_ID, index=10)]))
    html = r.to_html()
    assert "Not enough history" in html and "compared metrics" not in html


def test_html_show_all_metrics_opens_details():
    html = regressed()[0].to_html(all_metrics=True)
    assert "<details open>" in html


# ------------------------------------------------------------------------ Markdown


def test_markdown_github_and_slack():
    r, _ = regressed()
    gh = r.to_markdown()
    assert (
        gh.startswith("**nightly** \u00b7 job 1, run 100")
        and "| Metric |" in gh
        and "[Open run](" in gh
    )
    sl = r.to_markdown("slack")
    assert sl.startswith("*nightly*") and "|---" not in sl and "|Open run>" in sl
    assert "Code change in commit" in gh and "No input size data" in gh


# ------------------------------------------------------------------------- history


def test_history_row_matches_schema_and_is_json_safe():
    r, _ = regressed()
    row = history_row(r)
    assert list(row) == [c for c, _ in COLUMNS]
    assert row["top_cause"] == "code_change" and row["status"] == "regressed"
    assert row["generated_at"].tzinfo is None
    assert json.loads(row["suspects_json"])[0]["rule"] == "code_change"
    assert all(m["flagged"] for m in json.loads(row["metrics_json"]))
    assert json.loads(row["limitations_json"]) == r.limitations
    assert row["baseline_run_ids"] == r.baseline_run_ids
    assert all(f"{c} {t}" in DDL for c, t in COLUMNS)
    r2 = normal()
    assert history_row(r2)["top_cause"] is None and history_row(r2)["top_confidence"] is None


class FakeDF:
    def __init__(self, spark, rows, schema):
        self.spark, self.rows, self.schema = spark, rows, schema
        self.write = self

    def mode(self, m):
        self.spark.mode = m
        return self

    def saveAsTable(self, name):  # noqa: N802
        self.spark.saved.append((name, self.rows, self.schema))


class FakeSpark:
    def __init__(self, fail=False):
        self.saved, self.mode, self.fail = [], None, fail

    def createDataFrame(self, rows, schema):  # noqa: N802
        if self.fail:
            raise RuntimeError("spark is down")
        return FakeDF(self, rows, schema)


def test_save_appends_one_row_with_explicit_schema():
    r, _ = regressed()
    sp = FakeSpark()
    assert r.save("team_ops.joblens_runs", spark=sp) is True
    name, rows, schema = sp.saved[0]
    assert name == "team_ops.joblens_runs" and sp.mode == "append"
    assert len(rows) == 1 and len(rows[0]) == len(COLUMNS) and schema == DDL


def test_save_uses_configured_default_table(monkeypatch):
    monkeypatch.setenv("JOBLENS_HISTORY_TABLE", "ops.history")
    r, _ = regressed()
    sp = FakeSpark()
    r.save(spark=sp)
    assert sp.saved[0][0] == "ops.history"


def test_save_rejects_odd_table_names():
    r, _ = regressed()
    with pytest.raises(ValueError):
        r.save("t; drop table x", spark=FakeSpark())


def test_save_failure_raises_in_adhoc_and_is_swallowed_in_job():
    r, _ = regressed()
    with pytest.raises(RuntimeError):
        r.save("t", spark=FakeSpark(fail=True))
    r.mode = "in_job"
    assert r.save("t", spark=FakeSpark(fail=True)) is False
    assert any("Saving the report failed" in x for x in r.limitations)


# -------------------------------------------------------------------------- notify


@contextmanager
def webhook_server(statuses=(200,)):
    got: list[dict] = []
    seq = list(statuses)

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            body = self.rfile.read(int(self.headers["Content-Length"]))
            got.append({"path": self.path, "json": json.loads(body)})
            code = seq.pop(0) if len(seq) > 1 else seq[0]
            self.send_response(code)
            if code == 429:
                self.send_header("Retry-After", "0")
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        yield f"http://127.0.0.1:{srv.server_port}", got
    finally:
        srv.shutdown()


def test_notify_posts_slack_markdown_when_regressed():
    r, _ = regressed()
    with webhook_server() as (base, got):
        assert r.notify(slack_webhook=f"{base}/services/T/B/secretpart") is True
    assert got[0]["path"].endswith("secretpart")
    assert got[0]["json"]["text"].startswith("*nightly* \u00b7 job 1")


def test_notify_skips_when_not_regressed_unless_asked():
    r = normal()
    with webhook_server() as (base, got):
        assert r.notify(slack_webhook=f"{base}/h") is False and got == []
        assert r.notify(slack_webhook=f"{base}/h", only_if_regressed=False) is True and got


def test_notify_generic_webhook_gets_full_report():
    r, _ = regressed()
    with webhook_server() as (base, got):
        assert r.notify(webhook_url=f"{base}/generic") is True
    assert (
        got[0]["json"]["status"] == "regressed" and got[0]["json"]["report"]["run_id"] == TARGET_ID
    )


def test_notify_retries_once_on_429():
    r, _ = regressed()
    with webhook_server(statuses=(429, 200)) as (base, got):
        assert r.notify(slack_webhook=f"{base}/h") is True
    assert len(got) == 2


def test_notify_needs_https_and_never_leaks_the_url(caplog):
    r, _ = regressed()
    secret = "http://hooks.example.com/services/T0/B0/TOPSECRET"
    with pytest.raises(ValueError) as ei:
        r.notify(slack_webhook=secret)
    assert "TOPSECRET" not in str(ei.value)
    r.mode = "in_job"
    with caplog.at_level("DEBUG"):
        assert r.notify(slack_webhook=secret) is False
    assert "TOPSECRET" not in caplog.text and not any("TOPSECRET" in x for x in r.limitations)


def test_notify_with_no_url_sends_nothing():
    r, _ = regressed()
    assert send(r) is False


def test_notify_network_error_is_swallowed_in_job_only():
    r, _ = regressed()
    r.mode = "in_job"
    assert r.notify(slack_webhook="http://127.0.0.1:9/nothing-listens") is False
    r.mode = "adhoc"
    with pytest.raises(OSError):
        r.notify(slack_webhook="http://127.0.0.1:9/nothing-listens")


# ---------------------------------------------------------------------------- show


def test_show_uses_display_html_when_available(monkeypatch, capsys):
    shown = []
    monkeypatch.setattr(context, "find_display_html", lambda: shown.append)
    regressed()[0].show()
    assert shown and shown[0].startswith("<style>") and capsys.readouterr().out == ""


def test_show_falls_back_to_text_without_a_notebook(monkeypatch, capsys):
    monkeypatch.setattr(context, "find_display_html", lambda: None)
    regressed()[0].show()
    assert "Slower than usual" in capsys.readouterr().out


def test_show_falls_back_when_display_raises(monkeypatch, capsys):
    def boom(_):
        raise RuntimeError("no display")

    monkeypatch.setattr(context, "find_display_html", lambda: boom)
    regressed()[0].show()
    assert "Most likely cause" in capsys.readouterr().out


# ------------------------------------------------------------------- raise_if_slower


def test_raise_if_slower_is_opt_in_and_uses_the_threshold():
    r, _ = regressed()
    r.raise_if_slower(150)  # +100% < 150%: no raise
    with pytest.raises(SlowerThanThreshold):
        r.raise_if_slower(50)
    normal().raise_if_slower(50)


# ---------------------------------------------------------------------------- notebook


def test_run_report_does_everything_from_widget_strings(monkeypatch):
    _, w = regressed()
    sp = FakeSpark()
    secrets = {}
    with webhook_server() as (base, got):

        def get_secret(scope, key):
            secrets["asked"] = (scope, key)
            return f"{base}/hook"

        r = run_report(
            job_id="",
            run_id=str(TARGET_ID),
            self_task_key="joblens_report",
            warn_if_slower_pct="50",
            baseline="10",
            history_table="ops.runs",
            slack_secret="team-ops/joblens",
            get_secret=get_secret,
            client=w,
            spark=sp,
            show=False,
        )
    assert r.mode == "in_job" and r.status == "regressed"
    assert secrets["asked"] == ("team-ops", "joblens")
    assert sp.saved[0][0] == "ops.runs" and got and got[0]["json"]["text"]


def test_run_report_never_raises_even_when_everything_fails():
    class Dead:
        class jobs:  # noqa: N801
            def __getattr__(self, n):
                raise RuntimeError("down")

    def bad_secret(scope, key):
        raise PermissionError("no access to secret")

    r = run_report(
        job_id="1",
        run_id="2",
        history_table="t",
        slack_secret="a/b",
        get_secret=bad_secret,
        client=Dead(),
        spark=FakeSpark(fail=True),
        show=False,
    )
    assert r.limitations and r.run_id == 2


def test_run_report_with_blank_widgets_still_returns_a_report():
    r = run_report(job_id="", run_id="", client=FakeW([]), show=False)
    assert r.status == "insufficient_history" and r.limitations


def test_html_formats_before_after_evidence_readably():
    def sizes(w, snap, cfg):
        snap.extras["input.bytes"] = (250 if snap.run_id == TARGET_ID else 100) * 1024**3
        return []

    from joblens import api

    api.ENRICHERS[:] = [sizes]
    try:
        t = task_dict("load", seconds=3000, start=T0 + 10 * DAY)
        w = FakeW(history(10) + [run_dict(TARGET_ID, index=10, tasks=[t])])
        html = diagnose(run_id=TARGET_ID, client=w).to_html()
    finally:
        api.ENRICHERS[:] = []
    assert "100.0 GiB \u2192 250.0 GiB (+150%)" in html and "107374182400" not in html


def test_markdown_neutralises_injected_slack_and_github_syntax():
    r, _ = regressed()
    evil = "<!channel> <https://evil.example|click> `x` | *b*\n[l](https://e)"
    r.job_name = evil
    r.summary = evil
    r.suspects[0].title = evil
    r.suspects[0].fixes = [evil]
    r.limitations = [evil]
    r.cost.label = evil
    r.metrics[0].name = evil
    r.run_page_url = "https://ok.example/run/1"
    sl = r.to_markdown("slack")
    assert "<!channel>" not in sl and "<https://evil" not in sl and "&lt;!channel&gt;" in sl
    assert sl.count("<") == 1 and "|Open run>" in sl  # only the trusted run link
    gh = r.to_markdown()
    outside_code = re.sub(r"`[^`]*`", "", gh)  # text inside a code span is rendered literally
    assert "<!channel>" not in gh and "\\<" in gh and "[l](https://e)" not in outside_code
    assert all(
        line.replace("\\|", "").count("|") == 5 or not line.startswith("| `")
        for line in gh.splitlines()
    )
    r.run_page_url = "https://ok.example/a b|c)"
    assert "Open run" not in r.to_markdown()
    r.run_page_url = "javascript:alert(1)"
    assert "Open run" not in r.to_markdown("slack")
