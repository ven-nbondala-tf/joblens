"""Markdown for PR comments (github) and Slack messages (slack)."""

from __future__ import annotations

from .. import fmt
from ..models import MetricDiff, Report


def render_markdown(r: Report, flavor: str = "github", max_suspects: int = 3) -> str:
    slack = flavor == "slack"

    def b(t: str) -> str:
        return f"*{t}*" if slack else f"**{t}**"

    lines = [b(f"joblens: job {r.job_id} {r.job_name}".strip()) + f" (run {r.run_id})"]
    lines.append(f"{b(r.status.replace('_', ' ').upper())}: {r.headline}")
    lines += ["", r.summary]
    if r.suspects:
        lines += ["", b("Likely causes")]
        for i, s in enumerate(r.suspects[:max_suspects], 1):
            lines.append(f"{i}. {s.title} (confidence {s.confidence:.0%})")
            for f in s.fixes[:2]:
                lines.append(f"   - {f}")
    flagged = [m for m in r.metrics if m.flagged][:8]
    if flagged:
        lines += ["", b("What changed")]
        if slack:
            for m in flagged:
                lines.append(_metric_line(m))
        else:
            lines += ["| Metric | Baseline | This run | Change |", "|---|---:|---:|---:|"]
            for m in flagged:
                if m.kind == "numeric":
                    lines.append(
                        f"| `{m.name}` | {fmt.metric_value(m.baseline, m.unit)} | "
                        f"{fmt.metric_value(m.target, m.unit)} | {fmt.pct(m.pct_change)} |"
                    )
                else:
                    lines.append(f"| `{m.name}` | {m.baseline} | {m.target} | changed |")
    lines += ["", f"Cost: {r.cost.label}"]
    if r.limitations:
        lines += ["", b("Limitations")] + [f"- {x}" for x in r.limitations[:6]]
    if r.run_page_url:
        url = r.run_page_url
        lines += ["", f"<{url}|Open the run>" if slack else f"[Open the run]({url})"]
    return "\n".join(lines)


def _metric_line(m: MetricDiff) -> str:
    if m.kind == "numeric":
        return (
            f"- `{m.name}`: {fmt.metric_value(m.baseline, m.unit)} to "
            f"{fmt.metric_value(m.target, m.unit)} ({fmt.pct(m.pct_change)})"
        )
    return f"- `{m.name}`: {m.baseline} to {m.target}"
