"""Render sample reports for the README and docs from realistic, offline scenarios.

    python scripts/render_samples.py            # writes docs/samples/*.txt and *.md
    python scripts/render_samples.py --png      # also writes docs/images/*.png (needs playwright)

The scenarios use the same fake Databricks client as the tests, so the output is exactly what
joblens prints, but the job names, ids and numbers are invented. Screenshots from a real
workspace are better for the README once you have them (see docs/RECORDING.md).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from joblens import api, diagnose  # noqa: E402
from joblens.models import Report  # noqa: E402
from tests.conftest import DAY, T0, FakeW, run_dict, task_dict  # noqa: E402

JOB = 4182
TARGET = 9_120_455
JITTER = (-20, 10, 0, 25, -10, 15, -25, 5, 0, 20)


class Client(FakeW):
    def __init__(self, runs: list[dict], queries: list | None = None):
        super().__init__(runs, name="orders_daily")
        qs = queries or []

        class QH:
            def list(self, filter_by=None, **_):  # type: ignore[no-untyped-def]
                tr = filter_by.query_start_time_range
                res = [x for x in qs if tr.start_time_ms <= x.t <= tr.end_time_ms]
                return NS(res=res, has_next_page=False, next_page_token=None)

        self.query_history = QH()
        self.clusters = NS(events=lambda *a, **k: iter([]))


def _tasks(i: int, transform_s: float, workers: int = 8, serverless: bool = False) -> list[dict]:
    start = T0 + i * DAY
    j = JITTER[i % len(JITTER)]
    kw = {"serverless": True} if serverless else {"workers": workers, "node_type": "i3.2xlarge"}
    return [
        task_dict("ingest_orders", seconds=360 + j, start=start, **kw),
        task_dict("transform_orders", seconds=transform_s + 2 * j, start=start, **kw),
        task_dict("publish_marts", seconds=150 + j / 2, start=start, **kw),
    ]


def _history(serverless: bool = False) -> list[dict]:
    return [
        run_dict(
            1000 + i,
            job_id=JOB,
            index=i,
            tasks=_tasks(i, 720, serverless=serverless),
            commit="4e1c2a9f0b7d",
            git_url="https://github.com/acme/orders-pipeline",
        )
        for i in range(10)
    ]


def _with_inputs(fn, growth: float = 1.0):  # type: ignore[no-untyped-def]
    def enrich(w, snap, cfg):  # type: ignore[no-untyped-def]
        g = growth if snap.run_id == TARGET else 1.0 + (snap.run_id % 7) / 400
        snap.extras["input.bytes"] = 182 * 1024**3 * g
        snap.extras["input.rows"] = 1_410_000_000 * g
        snap.extras["input.files"] = 2_300 * g
        return []

    api.ENRICHERS[:] = [enrich]
    try:
        r = fn()
    finally:
        api.ENRICHERS[:] = []
    # The enricher stands in for diagnose(..., inputs=[...]) with a Spark session, so the
    # notes about not finding input tables do not apply to these samples.
    r.limitations = [x for x in r.limitations if "input tables" not in x]
    return r


def code_change() -> Report:
    """A commit made transform_orders three times slower. Input and compute are flat."""
    t = run_dict(
        TARGET,
        job_id=JOB,
        index=10,
        tasks=_tasks(10, 2210),
        commit="b93d07e51c44",
        git_url="https://github.com/acme/orders-pipeline",
    )
    return _with_inputs(lambda: diagnose(run_id=TARGET, client=Client(_history() + [t])), 1.03)


def mixed_causes() -> Report:
    """Fewer workers and more input in the same run. Two plausible causes."""
    t = run_dict(
        TARGET,
        job_id=JOB,
        index=10,
        tasks=[
            task_dict(
                "ingest_orders", seconds=410, start=T0 + 10 * DAY, workers=4, node_type="i3.2xlarge"
            ),
            task_dict(
                "transform_orders",
                seconds=1690,
                start=T0 + 10 * DAY,
                workers=4,
                node_type="i3.2xlarge",
            ),
            task_dict(
                "publish_marts", seconds=160, start=T0 + 10 * DAY, workers=4, node_type="i3.2xlarge"
            ),
        ],
        commit="4e1c2a9f0b7d",
        git_url="https://github.com/acme/orders-pipeline",
    )
    hist = [
        run_dict(
            1000 + i,
            job_id=JOB,
            index=i,
            tasks=_tasks(i, 720),
            commit="4e1c2a9f0b7d",
        )
        for i in range(10)
    ]
    return _with_inputs(lambda: diagnose(run_id=TARGET, client=Client(hist + [t])), 1.6)


def _q(text: str, run_id: int, secs: float, start_ms: int, spill: int = 0) -> NS:
    x = NS(
        query_text=text,
        statement_type="MERGE" if text.startswith("MERGE") else "SELECT",
        status=NS(value="FINISHED"),
        duration=int(secs * 1000),
        query_source=NS(job_info=NS(job_run_id=run_id, job_task_run_id=None)),
        metrics=NS(
            total_time_ms=int(secs * 1000),
            task_total_time_ms=int(secs * 6 * 1000),
            read_bytes=40 * 1024**3,
            spill_to_disk_bytes=spill,
        ),
    )
    x.t = start_ms + 5000
    return x


def serverless_statement() -> Report:
    """Serverless job: one MERGE got slower and spilled."""
    merge = (
        "MERGE INTO main.sales.orders_silver t USING updates s ON t.order_id = s.order_id "
        "WHEN MATCHED THEN UPDATE SET * WHEN NOT MATCHED THEN INSERT *"
    )
    agg = "SELECT customer_id, sum(amount) FROM main.sales.orders_silver GROUP BY customer_id"
    queries = []
    for i in range(10):
        queries += [_q(merge, 1000 + i, 610, T0 + i * DAY), _q(agg, 1000 + i, 95, T0 + i * DAY)]
    queries += [
        _q(merge, TARGET, 1780, T0 + 10 * DAY, spill=38 * 1024**3),
        _q(agg, TARGET, 99, T0 + 10 * DAY),
    ]
    t = run_dict(
        TARGET,
        job_id=JOB,
        index=10,
        tasks=_tasks(10, 1890, serverless=True),
        commit="4e1c2a9f0b7d",
    )
    return diagnose(run_id=TARGET, client=Client(_history(serverless=True) + [t], queries))


def normal() -> Report:
    t = run_dict(TARGET, job_id=JOB, index=10, tasks=_tasks(10, 735), commit="4e1c2a9f0b7d")
    return diagnose(run_id=TARGET, client=Client(_history() + [t]))


SCENARIOS = {
    "code-change": code_change,
    "mixed-causes": mixed_causes,
    "serverless-statement": serverless_statement,
    "normal": normal,
}

PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>{title}</title></head>
<body style="margin:0;padding:24px;background:{bg};color:{fg};
font-family:-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif">{body}</body></html>"""

THEMES = {"light": ("#ffffff", "#1f2328"), "dark": ("#1e1f22", "#e6e6e6")}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--png", action="store_true", help="also write PNG screenshots")
    args = ap.parse_args()
    out = ROOT / "docs" / "samples"
    out.mkdir(parents=True, exist_ok=True)
    import tempfile

    tmp = Path(tempfile.mkdtemp(prefix="joblens-samples-"))
    pages: list[tuple[str, Path]] = []
    for name, build in SCENARIOS.items():
        r = build()
        (out / f"{name}.txt").write_text(r.to_text() + "\n")
        (out / f"{name}.md").write_text(r.to_markdown() + "\n")
        for theme, (bg, fg) in THEMES.items():
            p = tmp / f"{name}-{theme}.html"
            p.write_text(PAGE.format(title=name, bg=bg, fg=fg, body=r.to_html()))
            pages.append((f"{name}-{theme}", p))
    print(f"wrote samples to {out}, HTML pages to {tmp}")
    if args.png:
        from playwright.sync_api import sync_playwright

        img = ROOT / "docs" / "images"
        img.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as pw:
            b = pw.chromium.launch(executable_path=_chrome())
            page = b.new_page(viewport={"width": 980, "height": 600}, device_scale_factor=2)
            for name, p in pages:
                page.goto(p.as_uri())
                page.locator(".jl").screenshot(path=str(img / f"{name}.png"))
            b.close()
        print(f"wrote screenshots to {img}")


def _chrome() -> str | None:
    import shutil

    return shutil.which("google-chrome") or shutil.which("chromium")


if __name__ == "__main__":
    main()
