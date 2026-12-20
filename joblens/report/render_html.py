"""Self-contained HTML card: inline CSS, no scripts, no external resources.

The layout follows what people look for first: is this run slower, by how much, why, and what
to do. Colours that depend on the theme use currentColor and translucent greys, so the card
reads in light and dark notebook themes. Every dynamic string is escaped.
"""

from __future__ import annotations

from html import escape
from typing import Any

from .. import fmt
from ..models import MetricDiff, Report, Suspect
from .explain import confidence_line, evidence_rows, metric_rows, note

STATUS = {
    "regressed": ("Slower than usual", "#cf222e"),
    "normal": ("Normal", "#1a7f37"),
    "improved": ("Faster than usual", "#0969da"),
    "insufficient_history": ("Not enough history", "#8c959f"),
}

CSS = """
.jl{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
font-size:14px;line-height:1.5;max-width:860px;color:inherit;
border:1px solid rgba(128,128,128,.3);border-radius:6px;padding:16px 20px}
.jl .t{font-size:18px;font-weight:600;margin:0}
.jl .ids{font-size:12px;opacity:.65;margin-top:2px}
.jl .v{margin:12px 0 4px;font-size:15px}
.jl .dot{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:7px}
.jl .stats{display:flex;flex-wrap:wrap;margin:12px 0 4px;border:1px solid rgba(128,128,128,.25);
border-radius:6px}
.jl .stat{flex:1 1 140px;padding:8px 12px;border-left:1px solid rgba(128,128,128,.25)}
.jl .stat:first-child{border-left:0}
.jl .sl{font-size:12px;opacity:.65}.jl .sv{font-size:16px;font-weight:600;
font-variant-numeric:tabular-nums}
.jl h4{font-size:14px;font-weight:600;margin:20px 0 6px}
.jl .ct{font-weight:600}.jl .cm{font-size:12px;opacity:.7;margin:1px 0 6px}
.jl .nt{font-size:13px;opacity:.8;margin:4px 0}
.jl .sub{font-size:13px;font-weight:600;margin:8px 0 2px}
.jl table{border-collapse:collapse;width:100%;margin:2px 0}
.jl th,.jl td{text-align:left;padding:4px 8px 4px 0;border-bottom:1px solid rgba(128,128,128,.2);
font-size:13px;vertical-align:top}
.jl th{font-weight:600;opacity:.75}
.jl td.n,.jl th.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.jl table.kv td:first-child{opacity:.7;width:34%}
.jl ol,.jl ul{margin:2px 0 4px 20px;padding:0}.jl li{margin:1px 0}
.jl code{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:12px}
.jl a{color:#0969da}
.jl details{margin:6px 0}.jl summary{cursor:pointer}
.jl .other{border-top:1px solid rgba(128,128,128,.2);padding:6px 0}
.jl .foot{font-size:12px;opacity:.6;margin-top:16px}
"""


def _safe_url(url: Any) -> str | None:
    u = str(url or "")
    return u if u.startswith(("https://", "http://")) else None


def _link(url: Any, text: str) -> str:
    u = _safe_url(url)
    return f'<a href="{escape(u, quote=True)}">{escape(text)}</a>' if u else escape(text)


def _evidence(s: Suspect) -> str:
    rows = []
    for r in evidence_rows(s):
        value = f"<code>{escape(r.value)}</code>" if r.code else escape(r.value)
        if r.url and _safe_url(r.url):
            value += f" &middot; {_link(r.url, 'view diff')}"
        rows.append(f"<tr><td>{escape(r.label)}</td><td>{value}</td></tr>")
    return f'<table class="kv">{"".join(rows)}</table>' if rows else ""


def _fixes(s: Suspect) -> str:
    if not s.fixes:
        return ""
    items = "".join(f"<li>{escape(f)}</li>" for f in s.fixes)
    return f'<div class="sub">Next steps</div><ol>{items}</ol>'


def _main_cause(s: Suspect) -> str:
    n = note(s)
    return (
        f'<div class="ct">{escape(s.title)}</div>'
        f'<div class="cm">{escape(confidence_line(s))}</div>'
        f"{_evidence(s)}" + (f'<div class="nt">{escape(n)}</div>' if n else "") + _fixes(s)
    )


def _other_cause(s: Suspect) -> str:
    return (
        f'<div class="other"><details><summary><span class="ct">{escape(s.title)}</span> '
        f'<span class="cm">&middot; {escape(confidence_line(s))}</span></summary>'
        f"{_evidence(s)}{_fixes(s)}</details></div>"
    )


def _metric_rows(ms: list[MetricDiff]) -> str:
    out = [
        f'<tr><td>{escape(row.label)}</td><td class="n">{escape(row.usual)}</td>'
        f'<td class="n">{escape(row.now)}</td><td class="n">{escape(row.change)}</td></tr>'
        for row in metric_rows(ms)
    ]
    head = (
        '<tr><th>Metric</th><th class="n">Usual</th><th class="n">This run</th>'
        '<th class="n">Change</th></tr>'
    )
    return f"<table>{head}{''.join(out)}</table>"


def _stats(r: Report) -> str:
    if r.duration_s is None or r.baseline_median_duration_s is None:
        return ""
    delta = r.duration_s - r.baseline_median_duration_s
    x = fmt.times(r.duration_s, r.baseline_median_duration_s)
    cells = [
        ("This run", fmt.seconds(r.duration_s)),
        (
            f"Usual (median of {len(r.baseline_run_ids)} runs)",
            fmt.seconds(r.baseline_median_duration_s),
        ),
        ("Difference", fmt.signed_seconds(delta) + (f" ({x})" if x else "")),
    ]
    if r.cost.value is not None and r.cost.pct_change is not None and r.cost.representative:
        cells.append((_cost_label(r), fmt.pct(r.cost.pct_change)))
    body = "".join(
        f'<div class="stat"><div class="sl">{escape(a)}</div>'
        f'<div class="sv">{escape(b)}</div></div>'
        for a, b in cells
    )
    return f'<div class="stats">{body}</div>'


def _cost_label(r: Report) -> str:
    return {
        "exact": "Billed cost",
        "estimated": "Estimated cost",
        "relative": "Compute used",
    }.get(r.cost.kind, "Cost")


def render_html(r: Report, show_all_metrics: bool = False) -> str:
    label, colour = STATUS.get(r.status, (r.status.replace("_", " ").capitalize(), "#8c959f"))
    parts = [f"<style>{CSS}</style>", '<div class="jl">']
    parts.append(f'<div class="t">{escape(r.job_name or f"Job {r.job_id}")}</div>')
    ids = f"Job {r.job_id} &middot; Run {r.run_id}"
    if r.compute_type not in ("", "unknown"):
        ids += f" &middot; {escape(r.compute_type)} compute"
    if r.mode == "in_job":
        ids += " &middot; checked from inside the run"
    if r.run_page_url:
        ids += f" &middot; {_link(r.run_page_url, 'Open run')}"
    parts.append(f'<div class="ids">{ids}</div>')
    parts.append(
        f'<div class="v"><span class="dot" style="background:{colour}"></span>'
        f"<b>{escape(label)}:</b> {escape(r.headline)}</div>"
    )
    parts.append(_stats(r))
    parts.append(f"<p>{escape(r.summary)}</p>")

    if r.suspects:
        parts.append("<h4>Most likely cause</h4>" + _main_cause(r.suspects[0]))
        if len(r.suspects) > 1:
            parts.append("<h4>Other possible causes</h4>")
            parts += [_other_cause(s) for s in r.suspects[1:]]

    flagged = [m for m in r.metrics if m.flagged]
    if flagged:
        parts.append("<h4>What changed</h4>" + _metric_rows(flagged[:25]))
    if r.metrics and (show_all_metrics or len(r.metrics) > len(flagged)):
        parts.append(
            f"<details{' open' if show_all_metrics else ''}><summary>All {len(r.metrics)} "
            f"compared metrics</summary>{_metric_rows(r.metrics)}</details>"
        )
    if r.statements:
        rows = "".join(
            f"<tr><td>{escape(s.status)}</td><td><code>{escape(s.preview[:120])}</code></td>"
            f'<td class="n">{escape(fmt.seconds(s.baseline_s))}</td>'
            f'<td class="n">{escape(fmt.seconds(s.target_s))}</td></tr>'
            for s in r.statements[:15]
        )
        parts.append(
            "<h4>SQL statements</h4><table><tr><th>Status</th><th>Statement</th>"
            f'<th class="n">Usual</th><th class="n">This run</th></tr>{rows}</table>'
        )
    if r.steps:
        rows = "".join(
            f"<tr><td><code>{escape(s.step)}</code></td>"
            f'<td class="n">{escape(fmt.seconds(s.baseline_s))}</td>'
            f'<td class="n">{escape(fmt.seconds(s.target_s))}</td>'
            f'<td class="n">{escape(fmt.pct(s.pct_change))}</td></tr>'
            for s in r.steps[:15]
        )
        parts.append(
            '<h4>Tracked steps</h4><table><tr><th>Step</th><th class="n">Usual</th>'
            f'<th class="n">This run</th><th class="n">Change</th></tr>{rows}</table>'
        )
    parts.append(f"<h4>Cost</h4><div>{escape(r.cost.label)}</div>")
    if r.limitations:
        items = "".join(f"<li>{escape(x)}</li>" for x in r.limitations)
        is_open = " open" if r.status == "insufficient_history" else ""
        parts.append(
            f"<details{is_open}><summary>What joblens could not check "
            f"({len(r.limitations)})</summary><ul>{items}</ul></details>"
        )
    foot = (
        f"Compared with {len(r.baseline_run_ids)} earlier successful run"
        f"{'' if len(r.baseline_run_ids) == 1 else 's'} &middot; joblens "
        f"{escape(r.joblens_version)} &middot; {r.generated_at:%d %b %Y, %H:%M} UTC"
    )
    if r.narration == "llm":
        foot += " &middot; summary written by a language model, numbers checked"
    parts.append(f'<div class="foot">{foot}</div>')
    parts.append("</div>")
    return "".join(parts)
