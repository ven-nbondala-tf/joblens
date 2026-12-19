"""Self-contained HTML card: inline CSS, no scripts, no external resources.

Colours that depend on the theme use currentColor and translucent greys, so the card reads in
light and dark notebook themes. Every dynamic string is escaped.
"""

from __future__ import annotations

from html import escape
from typing import Any

from .. import fmt
from ..models import MetricDiff, Report, Suspect

BADGE = {
    "regressed": ("REGRESSED", "#c62828"),
    "normal": ("NORMAL", "#2e7d32"),
    "improved": ("IMPROVED", "#1565c0"),
    "insufficient_history": ("NO HISTORY", "#616161"),
}

CSS = """
.jl{font-family:-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;font-size:14px;
line-height:1.5;max-width:880px;border:1px solid rgba(128,128,128,.35);border-radius:8px;
padding:16px 18px;color:inherit}
.jl h3{margin:0 0 4px;font-size:18px}.jl h4{margin:18px 0 6px;font-size:14px;opacity:.8;
text-transform:uppercase;letter-spacing:.04em}
.jl .badge{display:inline-block;color:#fff;font-weight:600;font-size:12px;padding:2px 9px;
border-radius:10px;margin-right:8px;vertical-align:middle}
.jl .head{font-size:17px;font-weight:600}.jl .meta{opacity:.7;font-size:12px;margin-top:2px}
.jl .box{border:1px solid rgba(128,128,128,.3);border-radius:6px;padding:8px 12px;margin:8px 0;
background:rgba(128,128,128,.07)}
.jl .bar{height:6px;border-radius:3px;background:rgba(128,128,128,.25);margin:4px 0 6px;
width:140px;display:inline-block;vertical-align:middle}
.jl .fill{height:6px;border-radius:3px;background:#1565c0}
.jl table{border-collapse:collapse;width:100%;margin:4px 0}
.jl th,.jl td{text-align:left;padding:3px 8px;border-bottom:1px solid rgba(128,128,128,.25);
font-size:13px}.jl td.n,.jl th.n{text-align:right;font-variant-numeric:tabular-nums}
.jl ul{margin:4px 0 4px 18px;padding:0}.jl code{font-size:12px;background:rgba(128,128,128,.18);
padding:1px 4px;border-radius:3px}.jl a{color:#1e88e5}
.jl summary{cursor:pointer;opacity:.8;margin-top:6px}
"""


def _safe_url(url: Any) -> str | None:
    u = str(url or "")
    return u if u.startswith(("https://", "http://")) else None


def _link(url: Any, text: str) -> str:
    u = _safe_url(url)
    return f'<a href="{escape(u, quote=True)}">{escape(text)}</a>' if u else escape(text)


def _fmt_value(v: Any) -> str:
    if isinstance(v, dict):
        return ", ".join(f"{escape(str(k))}: {_fmt_value(x)}" for k, x in v.items())
    if isinstance(v, list):
        return ", ".join(_fmt_value(x) for x in v)
    if isinstance(v, float):
        return f"{v:,.1f}"
    return escape(str(v))


def _evidence(ev: dict[str, Any]) -> str:
    rows = []
    for k, v in ev.items():
        if v in (None, "", [], {}):
            continue
        if k == "diff_url" and _safe_url(v):
            rows.append(f"<li>{escape(k)}: {_link(v, 'compare the two commits')}</li>")
        elif isinstance(v, dict) and {"before", "after"} <= set(v):
            unit = "bytes" if k.endswith("bytes") else ""
            rows.append(
                f"<li>{escape(k)}: {escape(fmt.metric_value(v['before'], unit))} &rarr; "
                f"{escape(fmt.metric_value(v['after'], unit))} "
                f"({escape(fmt.pct(v.get('pct_change')))})</li>"
            )
        elif k == "regressed_tasks" and isinstance(v, dict):
            tasks = ", ".join(f"<code>{escape(t)}</code> +{d:,.0f} s" for t, d in v.items())
            rows.append(f"<li>slower tasks: {tasks}</li>")
        elif k == "changes" and isinstance(v, list):
            for c in v:
                rows.append(
                    f"<li>task <code>{escape(str(c.get('task')))}</code>: "
                    f"{escape(str(c.get('setting')))} {escape(str(c.get('before')))} &rarr; "
                    f"{escape(str(c.get('after')))}</li>"
                )
        else:
            rows.append(f"<li>{escape(str(k))}: {_fmt_value(v)}</li>")
    return f"<ul>{''.join(rows)}</ul>" if rows else ""


def _suspect(i: int, s: Suspect) -> str:
    pct = int(round(s.confidence * 100))
    share = "" if s.explained_share is None else f" &middot; explains {s.explained_share:.0%}"
    fixes = "".join(f"<li>{escape(f)}</li>" for f in s.fixes)
    return (
        f'<div class="box"><b>{i}. {escape(s.title)}</b><br>'
        f'<span class="bar"><span class="fill" style="display:block;width:{pct}%"></span></span>'
        f" confidence {pct}%{share}"
        f"{_evidence(s.evidence)}<b>What to try</b><ul>{fixes}</ul></div>"
    )


def _metric_rows(ms: list[MetricDiff]) -> str:
    out = []
    for m in ms:
        if m.kind == "numeric":
            out.append(
                f"<tr><td><code>{escape(m.name)}</code></td>"
                f'<td class="n">{escape(fmt.metric_value(m.baseline, m.unit))}</td>'
                f'<td class="n">{escape(fmt.metric_value(m.target, m.unit))}</td>'
                f'<td class="n">{escape(fmt.pct(m.pct_change))}</td></tr>'
            )
        else:
            out.append(
                f"<tr><td><code>{escape(m.name)}</code></td>"
                f'<td class="n">{escape(str(m.baseline))}</td>'
                f'<td class="n">{escape(str(m.target))}</td><td class="n">changed</td></tr>'
            )
    head = (
        '<tr><th>Metric</th><th class="n">Baseline</th><th class="n">This run</th>'
        '<th class="n">Change</th></tr>'
    )
    return f"<table>{head}{''.join(out)}</table>"


def render_html(r: Report, show_all_metrics: bool = False) -> str:
    label, colour = BADGE.get(r.status, (r.status.upper(), "#616161"))
    parts = [f"<style>{CSS}</style>", '<div class="jl">']
    title = f"Job {r.job_id}" + (f" &middot; {escape(r.job_name)}" if r.job_name else "")
    parts.append(f"<h3>{title}</h3>")
    parts.append(
        f'<div><span class="badge" style="background:{colour}">{label}</span>'
        f'<span class="head">{escape(r.headline)}</span></div>'
    )
    meta = f"run {r.run_id} &middot; {escape(r.mode)} &middot; {escape(r.compute_type)} compute"
    if r.run_page_url:
        meta += f" &middot; {_link(r.run_page_url, 'open the run')}"
    parts.append(f'<div class="meta">{meta}</div>')
    parts.append(f"<p>{escape(r.summary)}</p>")
    if r.suspects:
        parts.append("<h4>Likely causes</h4>")
        parts += [_suspect(i, s) for i, s in enumerate(r.suspects, 1)]
    flagged = [m for m in r.metrics if m.flagged]
    if flagged:
        parts.append("<h4>What changed</h4>" + _metric_rows(flagged[:25]))
    if r.metrics and (show_all_metrics or len(r.metrics) > len(flagged)):
        parts.append(
            f"<details{' open' if show_all_metrics else ''}><summary>All {len(r.metrics)} "
            f"metrics compared</summary>{_metric_rows(r.metrics)}</details>"
        )
    if r.statements:
        rows = "".join(
            f"<tr><td>{escape(s.status)}</td><td><code>{escape(s.preview[:120])}</code></td>"
            f'<td class="n">{escape(fmt.seconds(s.baseline_s))}</td>'
            f'<td class="n">{escape(fmt.seconds(s.target_s))}</td></tr>'
            for s in r.statements[:15]
        )
        parts.append(
            "<h4>Statements</h4><table><tr><th>Status</th><th>Statement</th>"
            f'<th class="n">Before</th><th class="n">Now</th></tr>{rows}</table>'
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
            '<h4>Steps</h4><table><tr><th>Step</th><th class="n">Before</th>'
            f'<th class="n">Now</th><th class="n">Change</th></tr>{rows}</table>'
        )
    parts.append(f"<h4>Cost</h4><div>{escape(r.cost.label)}</div>")
    if r.limitations:
        items = "".join(f"<li>{escape(x)}</li>" for x in r.limitations)
        parts.append(f"<h4>Limitations</h4><ul>{items}</ul>")
    parts.append(
        f'<div class="meta">joblens {escape(r.joblens_version)} &middot; baseline of '
        f"{len(r.baseline_run_ids)} run(s) &middot; {r.generated_at:%Y-%m-%d %H:%M} UTC"
        + (" &middot; summary by a language model, numbers checked" if r.narration == "llm" else "")
        + "</div>"
    )
    parts.append("</div>")
    return "".join(parts)
