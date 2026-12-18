"""The committed code changed and runtime jumped while input and compute stayed flat."""

from __future__ import annotations

from typing import Any

from ..models import Suspect
from .base import COMPUTE_SETTINGS, Ctx


def _diff_url(url: str | None, old: str | None, new: str | None) -> str | None:
    if not (url and old and new):
        return None
    base = url.removesuffix(".git").rstrip("/")
    if "github.com" in base or "gitlab" in base:
        sep = "/-/compare" if "gitlab" in base else "/compare"
        return f"{base}{sep}/{old}...{new}"
    return None


def code_change(ctx: Ctx) -> list[Suspect]:
    commit = ctx.get("git.commit")
    if commit is None or not commit.flagged or not ctx.slower:
        return []
    compute_changed = bool(ctx.flagged_settings(COMPUTE_SETTINGS))
    inputs = ctx.input_metrics()
    input_grew = any(m.flagged and m.direction == "up" for m in inputs)
    flat = not compute_changed and not input_grew
    if flat and inputs:
        conf, note = 0.85, "Input size and compute are flat."
    elif flat:
        conf, note = 0.6, "Compute is flat. Input size was not available to confirm it is flat."
    else:
        conf, note = 0.35, "The commit changed, but input or compute changed too."
    regressed = ctx.task_deltas()
    old = ctx.baselines[0].git_commit if ctx.baselines else None
    evidence: dict[str, Any] = {
        "commit_before": str(commit.baseline),
        "commit_after": str(commit.target),
        "latest_baseline_commit": old,
        "branch": ctx.target.git_branch,
        "diff_url": _diff_url(ctx.target.git_url, old, ctx.target.git_commit),
        "regressed_tasks": {k: round(v, 1) for k, v in regressed.items()},
        "note": note,
    }
    fixes = [
        "Review the diff between the two commits, starting with the regressed tasks.",
        "Re-run the previous commit to confirm the change is the cause.",
    ]
    if regressed:
        top = max(regressed, key=lambda k: regressed[k])
        fixes.insert(0, f"Look first at task '{top}', which added {regressed[top]:.0f}s.")
    return [
        Suspect(
            rule="code_change",
            title="The code changed and the run got slower",
            confidence=ctx.confidence(conf),
            explained_share=ctx.share_of_delta(set(regressed)) if regressed else None,
            evidence=evidence,
            fixes=fixes,
            category="code",
        )
    ]
