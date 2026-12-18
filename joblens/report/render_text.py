"""Plain-text rendering of a Report."""

from __future__ import annotations

import textwrap

from .. import fmt
from ..models import Report

BADGE = {
    "regressed": "REGRESSED",
    "normal": "NORMAL",
    "improved": "IMPROVED",
    "insufficient_history": "NO HISTORY",
}


def render_text(r: Report, show_all_metrics: bool = False) -> str:
    out: list[str] = []
    out.append(f"joblens | job {r.job_id} {r.job_name} | run {r.run_id} | {r.mode}")
    out.append(f"[{BADGE.get(r.status, r.status)}] {r.headline}")
    out.append("")
    out.append(textwrap.fill(r.summary, 92))
    if r.suspects:
        out.append("\nSuspects (most likely first)")
        for i, s in enumerate(r.suspects, 1):
            share = "" if s.explained_share is None else f", explains {s.explained_share:.0%}"
            out.append(f"  {i}. {s.title}  [confidence {s.confidence:.0%}{share}]")
            for f in s.fixes:
                out.append(
                    textwrap.fill(f, 88, initial_indent="       - ", subsequent_indent="         ")
                )
    shown = [m for m in r.metrics if show_all_metrics or m.flagged]
    if shown:
        out.append("\nChanged metrics" if not show_all_metrics else "\nAll metrics")
        for m in shown[:25]:
            unit = m.unit
            if m.kind == "numeric":
                out.append(
                    f"  {m.name:<42} {fmt.metric_value(m.baseline, unit):>10} -> "
                    f"{fmt.metric_value(m.target, unit):<10} {fmt.pct(m.pct_change)}"
                )
            else:
                out.append(f"  {m.name:<42} {m.baseline} -> {m.target}")
    out.append(f"\nCost: {r.cost.label}")
    if r.limitations:
        out.append("\nLimitations")
        for lim in r.limitations:
            out.append(textwrap.fill(lim, 90, initial_indent="  - ", subsequent_indent="    "))
    if r.run_page_url:
        out.append(f"\nRun: {r.run_page_url}")
    return "\n".join(out)
