"""Plain-English summary written from the ranked suspects. Template-based (no LLM)."""

from __future__ import annotations

from . import fmt
from .models import MetricDiff, Suspect


def headline(status: str, pct: float | None, target_s: float | None, base_s: float | None) -> str:
    if status == "insufficient_history" or pct is None:
        return "No earlier runs to compare with"
    detail = f"{fmt.seconds(target_s)} vs a usual {fmt.seconds(base_s)}"
    return f"{fmt.pct(pct)} runtime ({detail})"


def _evidence_line(s: Suspect) -> str:
    ev = s.evidence
    if s.rule == "code_change":
        a, b = str(ev.get("commit_before", ""))[:8], str(ev.get("commit_after", ""))[:8]
        tasks = ev.get("regressed_tasks") or {}
        tail = (
            " Slower tasks: " + ", ".join(f"{k} (+{v:.0f} s)" for k, v in tasks.items()) + "."
            if tasks
            else ""
        )
        return f"The commit changed from {a} to {b}.{tail}"
    if s.rule == "data_growth":
        parts = [
            f"{k.replace('input.', 'input ')} {v['pct_change']:+.0f}%"
            for k, v in s.evidence.items()
            if isinstance(v, dict)
        ]
        return "Growth: " + ", ".join(parts) + "."
    if s.rule == "cluster_config_change":
        rows = ev.get("changes", [])
        return (
            "; ".join(
                f"task {r['task']}: {r['setting']} {r['before']} to {r['after']}" for r in rows[:3]
            )
            + "."
        )
    if s.rule == "queue_or_compute_wait":
        return (
            f"Queue time rose {ev.get('queue_added_s', 0):.0f} s and setup time rose "
            f"{ev.get('setup_added_s', 0):.0f} s."
        )
    return ""


def summarize(
    status: str,
    pct: float | None,
    target_s: float | None,
    base_s: float | None,
    suspects: list[Suspect],
    flagged: list[MetricDiff],
    low_history: bool,
    compute_type: str = "unknown",
) -> str:
    if status == "insufficient_history":
        return (
            "There are no earlier successful runs of this job to compare with, "
            "so joblens cannot say whether this run is unusual."
        )
    when = f"This run took {fmt.seconds(target_s)} against a usual {fmt.seconds(base_s)}"
    if status == "normal":
        return f"{when}. That is within the normal range for this job."
    if status == "improved":
        return f"{when} ({fmt.pct(pct)}). It is faster than usual."
    if not suspects:
        top = ", ".join(m.name for m in flagged[:4]) or "none"
        return (
            f"{when} ({fmt.pct(pct)}). No single cause found. The metrics that changed most "
            f"are: {top}. Enable step tracking with track()"
            + (
                " to give joblens more to work with."
                if compute_type == "serverless"
                else " or cluster log delivery to give joblens more to work with."
            )
        )
    first = suspects[0]
    parts = [
        f"{when} ({fmt.pct(pct)}).",
        f"The most likely cause: {first.title} (confidence {first.confidence:.0%}).",
        _evidence_line(first),
    ]
    if first.explained_share is not None:
        parts.append(f"It explains about {first.explained_share:.0%} of the extra time.")
    if len(suspects) > 1:
        parts.append("Also considered: " + "; ".join(s.title for s in suspects[1:3]) + ".")
    if low_history:
        parts.append("Confidence is low because there are few earlier runs.")
    return " ".join(p for p in parts if p)
