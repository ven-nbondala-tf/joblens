"""Plain-English summary written from the ranked suspects. Template-based (no LLM).

The summary is what most people read, so it is written the way an engineer would explain it to
a colleague: what happened, the most likely reason with the one number that matters, and what
else might be involved. Confidence is given in words here; the exact values stay in the data.
"""

from __future__ import annotations

from . import fmt
from .models import MetricDiff, Suspect


def headline(status: str, pct: float | None, target_s: float | None, base_s: float | None) -> str:
    if status == "insufficient_history" or pct is None:
        return "No earlier runs to compare with"
    t, b = fmt.seconds(target_s), fmt.seconds(base_s)
    if status == "normal":
        return f"{t}, in line with the usual {b}"
    return f"{t} instead of the usual {b} ({fmt.pct(pct)})"


def _lower_first(text: str) -> str:
    """Lower-case the first word for use mid-sentence, unless it is an acronym such as SQL."""
    first = text.split(" ", 1)[0]
    if len(first) > 1 and first.isupper():
        return text
    return text[:1].lower() + text[1:]


def _evidence_line(s: Suspect) -> str:
    """The cause as a clause that completes 'The most likely reason is ...'."""
    ev = s.evidence
    if s.rule == "code_change":
        a, b = fmt.short_sha(ev.get("commit_before")), fmt.short_sha(ev.get("commit_after"))
        tasks = ev.get("regressed_tasks") or {}
        if tasks:
            top = max(tasks, key=lambda k: tasks[k])
            return (
                f"a code change: task {top} became {fmt.seconds(float(tasks[top]))} slower "
                f"after the commit changed from {a} to {b}"
            )
        return f"a code change (commit {a} to {b})"
    if s.rule == "data_growth":
        grown = [
            f"{fmt.metric_label(k).lower()} grew {v['pct_change']:.0f}%"
            for k, v in ev.items()
            if isinstance(v, dict) and "pct_change" in v
        ]
        part = ev.get("slowed_part")
        if isinstance(part, dict):
            tail = f", and {part['part']} slowed {part['pct_change']:.0f}% with it"
        else:
            tail = ", in line with the slowdown" if ev.get("in_proportion", True) else ""
        return "more input data: " + " and ".join(grown[:2]) + tail
    if s.rule == "cluster_config_change":
        rows = ev.get("changes", [])
        if rows:
            r = rows[0]
            more = f" (and {fmt.plural(len(rows) - 1, 'other setting')})" if len(rows) > 1 else ""
            where = f"task {r['task']}" if len(r.get("tasks", [r["task"]])) == 1 else r["task"]
            return (
                f"a compute change: the {r['setting']} on {where} went from "
                f"{r['before']} to {r['after']}{more}"
            )
    if s.rule == "queue_or_compute_wait":
        wait = float(ev.get("queue_added_s") or 0) + float(ev.get("setup_added_s") or 0)
        return (
            f"waiting for compute: the run spent {fmt.seconds(wait)} longer queued or starting "
            "up, while the code itself ran at its usual speed"
        )
    if s.rule == "runtime_change":
        rows = ev.get("changes", [])
        if rows:
            r = rows[0]
            return f"a runtime change on task {r['task']}, from {r['before']} to {r['after']}"
    if s.rule == "statement_regression":
        rows = ev.get("statements") or []
        if rows:
            r = rows[0]
            what = str(r.get("statement") or "one statement").split(" ")[0]
            kind = f"a {what} statement" if what.isupper() else "one statement"
            n = len(rows)
            more = f" ({n} statements got slower in total)" if n > 1 else ""
            before, after = fmt.seconds_pair(r.get("before_s"), r.get("after_s"))
            return f"a slower SQL statement: {kind} went from {before} to {after}{more}"
    if s.rule == "step_regression":
        rows = ev.get("steps") or []
        if rows:
            r = rows[0]
            before, after = fmt.seconds_pair(r.get("before_s"), r.get("after_s"))
            return f"the step '{r.get('step')}', which went from {before} to {after}"
    if s.rule == "new_statement":
        rows = ev.get("statements") or []
        n = len(rows)
        added = float(ev.get("seconds_added") or 0)
        what = (
            "a SQL statement that earlier runs did not have"
            if n == 1
            else (f"{n} SQL statements that earlier runs did not have")
        )
        return f"{what}, which added {fmt.seconds(added)}"
    return _lower_first(s.title)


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
    t, b = fmt.seconds(target_s), fmt.seconds(base_s)
    delta = (target_s or 0.0) - (base_s or 0.0)
    if status == "normal":
        return f"This run took {t}. That is within the normal range for this job (usually {b})."
    if status == "improved":
        return f"This run took {t}, which is {fmt.seconds(abs(delta))} faster than the usual {b}."
    opening = f"This run took {t}, which is {fmt.seconds(delta)} longer than the usual {b}."
    if not suspects:
        names = [fmt.metric_label(m.name) for m in flagged if m.name != "wall_s"][:3]
        changed = f" The biggest changes were in: {', '.join(names)}." if names else ""
        return (
            f"{opening} joblens could not tie it to a single cause.{changed} Timing the steps "
            "inside the slow task with track()"
            + (
                " gives it more to work with."
                if compute_type == "serverless"
                else ", or turning on cluster log delivery, gives it more to work with."
            )
        )
    first = suspects[0]
    parts = [opening, f"The most likely reason is {_evidence_line(first)}."]
    code = next((s for s in suspects[1:] if s.rule == "code_change"), None)
    if code and first.rule in ("new_statement", "statement_regression", "step_regression"):
        # The commit is usually why a statement or step changed, so say how they connect.
        sha = fmt.short_sha(code.evidence.get("commit_after"))
        parts.append(
            f"The Git commit also changed in this run (to {sha}), so that commit probably caused "
            "this. Check its diff."
        )
        suspects = [s for s in suspects if s is not code]
    if first.rule == "data_growth" and first.evidence.get("slowed_part"):
        # The slower step or statement is how the growth showed up, not a second cause.
        suspects = [first] + [
            s for s in suspects[1:] if s.rule not in ("step_regression", "statement_regression")
        ]
    if len(suspects) > 1:
        others = [_lower_first(s.title) for s in suspects[1:3]]
        parts.append("Also possible: " + "; ".join(others) + ".")
    if low_history:
        parts.append(
            "There are only a few earlier runs to compare with, so treat this as a lead to "
            "check rather than a conclusion."
        )
    return " ".join(p for p in parts if p)
