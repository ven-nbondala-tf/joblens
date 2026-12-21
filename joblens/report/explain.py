"""Turn a suspect's evidence into short, labelled rows that read the same in every output.

Renderers (HTML, text, Markdown) call ``evidence_rows`` and escape the result for their own
format, so the wording lives in one place. Internal fields that only help the rules are left
out.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .. import fmt
from ..models import MetricDiff, Suspect

_HIDDEN = {
    "latest_baseline_commit",
    "reduces_capacity",
    "fingerprint",
    "switched_to_standard",
    "runtime_pct_change",
    "in_proportion",
    "slowed_part",
    "note",
    "commit_before",
    "commit_after",
    "diff_url",
    "seconds_added",
}

_LABELS = {
    "branch": "Branch",
    "regressed_tasks": "Slower tasks",
    "queue_added_s": "Extra time in queue",
    "setup_added_s": "Extra start-up time",
    "execution_change_pct": "Execution time change",
    "average_file_size_bytes": "Average file size",
    "skew_ratio": "Slowest task vs typical",
    "straggler_s": "Slowest task",
    "availability": "Instances",
    "before": "Before",
    "after": "Now",
}


@dataclass
class Row:
    label: str
    value: str
    url: str | None = None  # the value links here when set (http or https only)
    code: bool = False  # the value is a name (task, table, commit) and is shown as code


def _unit_for(key: str) -> str:
    if key.endswith("bytes"):
        return "bytes"
    if key.endswith("_s"):
        return "s"
    return ""


def _before_after(key: str, v: dict[str, Any]) -> str:
    unit = _unit_for(key)
    if key in ("skew_ratio",):
        b = f"{float(v['before']):.1f}\u00d7" if v.get("before") is not None else "n/a"
        a = f"{float(v['after']):.1f}\u00d7" if v.get("after") is not None else "n/a"
        return f"{b} \u2192 {a}"
    b = fmt.metric_value(v.get("before"), unit) if unit else fmt.number(v.get("before"))
    a = fmt.metric_value(v.get("after"), unit) if unit else fmt.number(v.get("after"))
    pct = v.get("pct_change")
    tail = f" ({fmt.pct(pct)})" if isinstance(pct, (int, float)) else ""
    return f"{b} \u2192 {a}{tail}"


def evidence_rows(s: Suspect) -> list[Row]:
    ev = s.evidence
    rows: list[Row] = []
    if s.rule == "code_change":
        before, after = (
            fmt.short_sha(ev.get("commit_before")),
            fmt.short_sha(ev.get("commit_after")),
        )
        url = ev.get("diff_url")
        rows.append(
            Row(
                "Commit",
                f"{before} \u2192 {after}",
                url if isinstance(url, str) and url.startswith(("https://", "http://")) else None,
                code=True,
            )
        )
    for k, v in ev.items():
        if k in _HIDDEN or v in (None, "", [], {}):
            continue
        if k == "regressed_tasks" and isinstance(v, dict):
            for task, added in sorted(v.items(), key=lambda kv: -float(kv[1]))[:3]:
                rows.append(Row(f"Task {task}", f"{fmt.signed_seconds(float(added))}"))
        elif k == "changes" and isinstance(v, list):
            for c in v[:4]:
                where = c.get("task")
                rows.append(
                    Row(
                        f"{c.get('setting')}, {where}".capitalize()
                        if " tasks" in str(where)
                        else f"{where}: {c.get('setting')}",
                        f"{c.get('before')} \u2192 {c.get('after')}",
                    )
                )
        elif k == "statements" and isinstance(v, list):
            for st in v[:3]:
                text = str(st.get("statement") or "(statement text not stored)")
                if st.get("before_s") is not None:
                    before, after = fmt.seconds_pair(st.get("before_s"), st.get("after_s"))
                    label = f"Slower statement, {before} \u2192 {after}"
                else:
                    label = f"New statement, {fmt.seconds(st.get('after_s'))}"
                rows.append(Row(label, text[:140], code=True))
        elif k == "steps" and isinstance(v, list):
            for st in v[:3]:
                rows.append(
                    Row(
                        f"Step {st.get('step')}",
                        f"{fmt.seconds(st.get('before_s'))} \u2192 "
                        f"{fmt.seconds(st.get('after_s'))}",
                    )
                )
        elif isinstance(v, dict) and {"before", "after"} <= set(v):
            label = _LABELS.get(k) or fmt.metric_label(k)
            rows.append(Row(label, _before_after(k, v)))
        elif k.endswith("_s") and isinstance(v, (int, float)):
            rows.append(Row(_LABELS.get(k, k), fmt.signed_seconds(float(v))))
        elif k.endswith("_pct") and isinstance(v, (int, float)):
            rows.append(Row(_LABELS.get(k, k), fmt.pct(float(v))))
        else:
            rows.append(Row(_LABELS.get(k, k.replace("_", " ").capitalize()), str(v)))
    return rows


def note(s: Suspect) -> str:
    """A one-line qualifier a rule attached to its evidence, if any."""
    n = s.evidence.get("note")
    return str(n) if n else ""


def confidence_line(s: Suspect) -> str:
    """'High confidence · accounts for most of the slowdown'."""
    parts = [f"{fmt.confidence_word(s.confidence)} confidence"]
    share = fmt.share_phrase(s.explained_share)
    if share:
        parts.append(f"accounts for {share}")
    return " \u00b7 ".join(parts)


@dataclass
class MetricRow:
    label: str
    usual: str
    now: str
    change: str


def _values(m: MetricDiff) -> tuple[str, str, str]:
    if m.kind == "numeric":
        change = fmt.pct(m.pct_change)
        if m.pct_change is None and not m.baseline and m.target:
            change = "new"
        elif m.pct_change is None and (m.baseline or 0) == (m.target or 0):
            change = "no change"
        return (
            fmt.metric_value(m.baseline, m.unit),
            fmt.metric_value(m.target, m.unit),
            change,
        )
    same = str(m.baseline) == str(m.target)
    return fmt.short_sha(m.baseline), fmt.short_sha(m.target), "same" if same else "changed"


def metric_rows(metrics: list[MetricDiff]) -> list[MetricRow]:
    """Metrics in reading order with readable names.

    The same setting changed the same way on several tasks (for example every task's worker
    count went from 8 to 4) becomes one row, so a job with twenty tasks does not print twenty
    near-identical lines.
    """
    # With a single input table its own rows repeat the input totals, so show the totals only.
    tables = {m.name.rsplit(".", 1)[0] for m in metrics if m.name.startswith("input.table.")}
    if len(tables) == 1:
        metrics = [m for m in metrics if not m.name.startswith("input.table.")]
    ordered = sorted(metrics, key=lambda m: fmt.metric_order(m.name))
    groups: dict[tuple[str, str, str, str], list[MetricDiff]] = {}
    keys: list[tuple[str, str, str, str]] = []
    for m in ordered:
        if m.name.startswith("task.") and not m.name.endswith(".duration_s"):
            setting = m.name.rsplit(".", 1)[-1]
            base, now, change = _values(m)
            k = (setting, base, now, change)
        else:
            k = (m.name, "", "", "")
        if k not in groups:
            groups[k] = []
            keys.append(k)
        groups[k].append(m)
    out: list[MetricRow] = []
    for k in keys:
        ms = groups[k]
        base, now, change = _values(ms[0])
        if len(ms) == 1:
            label = fmt.metric_label(ms[0].name)
        else:
            setting = fmt.metric_label(f"task.x.{k[0]}").split(": ", 1)[1]
            label = f"{setting[:1].upper()}{setting[1:]} ({len(ms)} tasks)"
        out.append(MetricRow(label, base, now, change))
    return out
