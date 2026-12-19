"""Markdown for PR comments (github) and Slack messages (slack).

Every dynamic value (job names, task keys, commits, parameters, evidence) can be written by
someone other than the reader, so it is escaped for the target format before it is placed in the
message. Only the run link is built from a URL, and only when it is http or https.
"""

from __future__ import annotations

import re

from ..models import Report
from .explain import confidence_line, metric_rows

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


STATUS = {
    "regressed": "Slower than usual",
    "normal": "Normal",
    "improved": "Faster than usual",
    "insufficient_history": "Not enough history",
}


def render_markdown(r: Report, flavor: str = "github", max_suspects: int = 3) -> str:
    slack = flavor == "slack"
    esc = _slack if slack else _gh

    def b(t: str) -> str:
        return f"*{t}*" if slack else f"**{t}**"

    name = esc(r.job_name) if r.job_name else f"Job {r.job_id}"
    lines = [f"{b(name)} \u00b7 job {r.job_id}, run {r.run_id}"]
    lines.append(f"{b(STATUS.get(r.status, r.status))}: {esc(r.headline)}")
    lines += ["", esc(r.summary)]
    if r.suspects:
        first = r.suspects[0]
        lines += ["", b("Most likely cause") + f": {esc(first.title)}"]
        lines.append(f"_{esc(confidence_line(first))}_")
        for f in first.fixes[:3]:
            lines.append(f"- {esc(f)}")
        others = r.suspects[1:max_suspects]
        if others:
            lines += ["", b("Other possible causes")]
            lines += [f"- {esc(s.title)} ({esc(confidence_line(s))})" for s in others]
    flagged = [m for m in r.metrics if m.flagged]
    if flagged:
        rows = metric_rows(flagged)[:8]
        lines += ["", b("What changed")]
        if slack:
            for m in rows:
                tail = f" ({_slack(m.change)})" if m.change not in ("changed", "n/a") else ""
                lines.append(f"- {_slack(m.label)}: {_slack(m.usual)} to {_slack(m.now)}{tail}")
        else:
            lines += ["| Metric | Usual | This run | Change |", "|---|---:|---:|---:|"]
            for m in rows:
                lines.append(
                    f"| {_gh(m.label)} | {_gh(m.usual)} | {_gh(m.now)} | {_gh(m.change)} |"
                )
    lines += ["", f"Cost: {esc(r.cost.label)}"]
    if r.limitations:
        lines += ["", b("What joblens could not check")]
        lines += [f"- {esc(x)}" for x in r.limitations[:6]]
    url = _safe_url(r.run_page_url)
    if url:
        lines += ["", f"<{url}|Open run>" if slack else f"[Open run]({url})"]
    return "\n".join(lines)
