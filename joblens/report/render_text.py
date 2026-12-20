"""Plain-text rendering of a Report, for terminals, logs and job output."""

from __future__ import annotations

import textwrap

from .. import fmt
from ..models import Report
from .explain import confidence_line, evidence_rows, metric_rows, note

STATUS = {
    "regressed": "Slower than usual",
    "normal": "Normal",
    "improved": "Faster than usual",
    "insufficient_history": "Not enough history",
}


def _ascii(text: str) -> str:
    return text.replace("\u2192", "->").replace("\u00d7", "x")


def render_text(r: Report, show_all_metrics: bool = False) -> str:
    out: list[str] = []
    where = f"job {r.job_id}, run {r.run_id}"
    if r.compute_type not in ("", "unknown"):
        where += f", {r.compute_type} compute"
    out.append(f"{r.job_name or 'Job ' + str(r.job_id)} ({where})")
    out.append(f"{STATUS.get(r.status, r.status)}: {r.headline}")
    out.append("")
    out.append(textwrap.fill(r.summary, 92))

    if r.suspects:
        first = r.suspects[0]
        out += ["", "Most likely cause", f"  {first.title}", f"  {confidence_line(first)}"]
        rows = evidence_rows(first)
        width = max((len(x.label) for x in rows), default=0)
        for x in rows:
            out.append(f"    {x.label:<{width}}  {x.value}")
        if note(first):
            out.append(f"    {note(first)}")
        if first.fixes:
            out.append("  Next steps")
            for i, f in enumerate(first.fixes, 1):
                out.append(
                    textwrap.fill(f, 88, initial_indent=f"    {i}. ", subsequent_indent="       ")
                )
        if len(r.suspects) > 1:
            out += ["", "Other possible causes"]
            for s in r.suspects[1:]:
                out.append(
                    textwrap.fill(
                        f"{s.title} ({confidence_line(s)})",
                        90,
                        initial_indent="  - ",
                        subsequent_indent="    ",
                    )
                )

    shown = [m for m in r.metrics if show_all_metrics or m.flagged]
    if shown:
        rows_m = metric_rows(shown[:40] if show_all_metrics else shown[:25])
        lw = min(max(len(m.label) for m in rows_m), 44)
        out += ["", "All compared metrics" if show_all_metrics else "What changed"]
        out.append(f"  {'':<{lw}}  {'Usual':>12}  {'This run':>12}  {'Change':>8}")
        for m in rows_m:
            out.append(f"  {m.label[:lw]:<{lw}}  {m.usual:>12}  {m.now:>12}  {m.change:>8}")

    out += ["", textwrap.fill(f"Cost: {r.cost.label}", 92, subsequent_indent="  ")]
    if r.limitations:
        out += ["", "What joblens could not check"]
        for lim in r.limitations:
            out.append(textwrap.fill(lim, 90, initial_indent="  - ", subsequent_indent="    "))
    out += [
        "",
        f"Compared with {fmt.plural(len(r.baseline_run_ids), 'earlier successful run')}. "
        f"joblens {r.joblens_version}.",
    ]
    if r.run_page_url:
        out.append(f"Open run: {r.run_page_url}")
    return _ascii("\n".join(out))
