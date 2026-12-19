"""Command line: ``joblens diagnose | compare | sweep``.

Exit codes: 0 success, 1 error (no auth, unknown run), 2 a threshold you set was exceeded
(``--fail-if-slower`` or ``--fail-on-regression``), 64 bad usage.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from typing import Any

from . import __version__
from .api import compare, diagnose
from .errors import JoblensError
from .models import Report
from .sweep import SweepResult, sweep

OK, ERROR, THRESHOLD, USAGE = 0, 1, 2, 64
FORMATS = ("text", "json", "markdown", "html")


def _common(p: argparse.ArgumentParser) -> None:
    p.add_argument("--profile", help="Databricks CLI profile (default: standard authentication)")
    p.add_argument("--format", choices=FORMATS, default="text", help="output format")
    p.add_argument("--output", "-o", help="write to this file instead of the terminal")
    p.add_argument("--warehouse-id", help="SQL warehouse used to read system tables from here")
    p.add_argument("--billing-view", help="billing usage table, e.g. system.billing.usage")
    p.add_argument("--no-collectors", action="store_true", help="only use the Jobs API")
    p.add_argument("--store-sql-text", action="store_true", help="show normalized SQL previews")
    p.add_argument("--debug", action="store_true", help="show tracebacks")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="joblens", description="Explain why a Databricks job run got slower or more expensive."
    )
    p.add_argument("--version", action="version", version=f"joblens {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("diagnose", help="explain one run against the job's own history")
    d.add_argument("--job-id", type=int, help="diagnose the latest completed run of this job")
    d.add_argument("--run-id", type=int, help="diagnose this run")
    d.add_argument("--baseline", type=int, help="how many earlier runs to compare with")
    d.add_argument("--baseline-since", help="only use earlier runs newer than this, e.g. 14d")
    d.add_argument("--match-params", action="store_true", help="only runs with the same parameters")
    d.add_argument("--inputs", help="comma separated input tables, e.g. main.s.orders,main.s.cust")
    d.add_argument("--all-metrics", action="store_true", help="include unchanged metrics")
    d.add_argument("--fail-if-slower", type=float, metavar="PCT", help="exit 2 if slower by PCT")
    _common(d)

    c = sub.add_parser("compare", help="explain how one run differs from a chosen earlier run")
    c.add_argument("baseline_run", type=int, help="the run that was fine")
    c.add_argument("run", type=int, help="the run to explain")
    _common(c)

    s = sub.add_parser("sweep", help="check many jobs and list the ones that got slower")
    s.add_argument("--job-id", type=int, action="append", help="repeat for several jobs")
    s.add_argument("--since", default="1d", help="only runs that started within this, e.g. 1d")
    s.add_argument("--max-jobs", type=int, default=50)
    s.add_argument("--workers", type=int, default=4)
    s.add_argument("--only-regressed", action="store_true")
    s.add_argument("--fail-on-regression", action="store_true", help="exit 2 if any job regressed")
    _common(s)
    return p


def _client(profile: str | None) -> Any:
    from databricks.sdk import WorkspaceClient

    return WorkspaceClient(profile=profile) if profile else WorkspaceClient()


def _render_report(r: Report, fmt: str, all_metrics: bool = False) -> str:
    if fmt == "json":
        return r.to_json()
    if fmt == "markdown":
        return r.to_markdown()
    if fmt == "html":
        return r.to_html(all_metrics=all_metrics)
    from .report.render_text import render_text

    return render_text(r, show_all_metrics=all_metrics)


def _render_sweep(res: SweepResult, fmt: str, only_regressed: bool) -> str:
    if fmt == "json":
        return json.dumps(res.to_dict(), indent=2, default=str)
    if fmt == "markdown":
        return res.to_markdown(only_regressed)
    if fmt == "html":
        raise JoblensError("The sweep summary has no html format. Use text, markdown or json.")
    return res.to_text(only_regressed)


def _emit(text: str, output: str | None) -> None:
    if output:
        with open(output, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    else:
        print(text)


def _kwargs(a: argparse.Namespace) -> dict[str, Any]:
    kw: dict[str, Any] = {"collectors": not a.no_collectors}
    if a.store_sql_text:
        kw["store_sql_text"] = True
    if a.warehouse_id:
        kw["warehouse_id"] = a.warehouse_id
    if a.billing_view:
        kw["billing_view"] = a.billing_view
    return kw


def run(a: argparse.Namespace, client: Any | None = None) -> int:
    w = client if client is not None else _client(a.profile)
    if a.cmd == "diagnose":
        if a.job_id is None and a.run_id is None:
            print("joblens: pass --job-id or --run-id", file=sys.stderr)
            return USAGE
        kw = _kwargs(a)
        if a.inputs:
            kw["inputs"] = [x.strip() for x in a.inputs.split(",") if x.strip()]
        r = diagnose(
            job_id=a.job_id,
            run_id=a.run_id,
            baseline=a.baseline,
            baseline_since=a.baseline_since,
            match_params=a.match_params,
            client=w,
            **kw,
        )
        _emit(_render_report(r, a.format, a.all_metrics), a.output)
        slow = r.duration_change_pct
        if a.fail_if_slower is not None and slow is not None and slow >= a.fail_if_slower:
            return THRESHOLD
        return OK
    if a.cmd == "compare":
        r = compare(a.baseline_run, a.run, client=w, **_kwargs(a))
        _emit(_render_report(r, a.format), a.output)
        return OK
    res = sweep(
        a.job_id,
        since=a.since,
        max_jobs=a.max_jobs,
        workers=a.workers,
        only_regressed=a.only_regressed,
        client=w,
        **_kwargs(a),
    )
    _emit(_render_sweep(res, a.format, a.only_regressed), a.output)
    return THRESHOLD if a.fail_on_regression and res.regressed else OK


def main(argv: Sequence[str] | None = None, *, client: Any | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as e:  # argparse exits itself on --help, --version and bad usage
        return OK if e.code in (0, None) else USAGE
    try:
        return run(args, client)
    except (JoblensError, ValueError, OSError) as e:
        if args.debug:
            raise
        print(f"joblens: {e}", file=sys.stderr)
        return ERROR
    except Exception as e:  # noqa: BLE001 - SDK auth and API errors
        if args.debug:
            raise
        print(f"joblens: {type(e).__name__}: {str(e)[:200]}", file=sys.stderr)
        return ERROR


if __name__ == "__main__":
    raise SystemExit(main())
