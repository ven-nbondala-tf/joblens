"""Markdown for PR comments (github) and Slack messages (slack).

Every dynamic value (job names, task keys, commits, parameters, evidence) can be written by
someone other than the reader, so it is escaped for the target format before it is placed in the
message. Only the run link is built from a URL, and only when it is http or https.
"""

from __future__ import annotations

import re

from .. import fmt
from ..models import MetricDiff, Report

_MD_SPECIAL = re.compile(r"([\\`*_{}\[\]<>()#+!|~])")


def _slack(text: object) -> str:
    """Slack mrkdwn: & < > are control characters (links, @channel, <!here>)."""
    s = str(text).replace("\r", " ").replace("\n", " ")
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _gh(text: object) -> str:
    """GitHub Markdown: neutralise formatting, links, HTML and table pipes."""
    s = str(text).replace("\r", " ").replace("\n", " ")
    return _MD_SPECIAL.sub(r"\\\1", s)


def _code(text: object, slack: bool) -> str:
    """Inline code with the content made safe for the flavour."""
    s = str(text).replace("`", "'").replace("\r", " ").replace("\n", " ")
    s = _slack(s) if slack else s.replace("|", "\\|").replace("<", "&lt;").replace(">", "&gt;")
    return f"`{s}`"


def _safe_url(url: str | None) -> str | None:
    if url and url.startswith(("https://", "http://")) and not any(c in url for c in " <>|()"):
        return url
    return None


def render_markdown(r: Report, flavor: str = "github", max_suspects: int = 3) -> str:
    slack = flavor == "slack"
    esc = _slack if slack else _gh

    def b(t: str) -> str:
        return f"*{t}*" if slack else f"**{t}**"

    title = f"joblens: job {r.job_id} {esc(r.job_name)}".strip()
    lines = [b(title) + f" (run {r.run_id})"]
    lines.append(f"{b(r.status.replace('_', ' ').upper())}: {esc(r.headline)}")
    lines += ["", esc(r.summary)]
    if r.suspects:
        lines += ["", b("Likely causes")]
        for i, s in enumerate(r.suspects[:max_suspects], 1):
            lines.append(f"{i}. {esc(s.title)} (confidence {s.confidence:.0%})")
            for f in s.fixes[:2]:
                lines.append(f"   - {esc(f)}")
    flagged = [m for m in r.metrics if m.flagged][:8]
    if flagged:
        lines += ["", b("What changed")]
        if slack:
            lines += [_metric_line(m) for m in flagged]
        else:
            lines += ["| Metric | Baseline | This run | Change |", "|---|---:|---:|---:|"]
            for m in flagged:
                lines.append(_metric_row(m))
    lines += ["", f"Cost: {esc(r.cost.label)}"]
    if r.limitations:
        lines += ["", b("Limitations")] + [f"- {esc(x)}" for x in r.limitations[:6]]
    url = _safe_url(r.run_page_url)
    if url:
        lines += ["", f"<{url}|Open the run>" if slack else f"[Open the run]({url})"]
    return "\n".join(lines)


def _vals(m: MetricDiff) -> tuple[str, str, str]:
    if m.kind == "numeric":
        return (
            fmt.metric_value(m.baseline, m.unit),
            fmt.metric_value(m.target, m.unit),
            fmt.pct(m.pct_change),
        )
    return str(m.baseline), str(m.target), "changed"


def _metric_line(m: MetricDiff) -> str:
    base, target, change = _vals(m)
    tail = f" ({_slack(change)})" if m.kind == "numeric" else ""
    return f"- {_code(m.name, True)}: {_slack(base)} to {_slack(target)}{tail}"


def _metric_row(m: MetricDiff) -> str:
    base, target, change = _vals(m)
    return f"| {_code(m.name, False)} | {_gh(base)} | {_gh(target)} | {_gh(change)} |"
