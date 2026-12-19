"""The input table has many more files for about the same amount of data."""

from __future__ import annotations

from ..models import Suspect
from .base import Ctx


def small_files(ctx: Ctx) -> list[Suspect]:
    p = ctx.primary
    files = ctx.get("input.files")
    if (
        not ctx.slower
        or p is None
        or files is None
        or not (files.flagged and files.direction == "up")
    ):
        return []
    if files.baseline is None or files.target is None or not files.baseline:
        return []
    size = ctx.get("input.bytes")
    size_growth = (size.pct_change or 0.0) if size is not None else 0.0
    file_growth = float(files.pct_change or 0.0)
    # If the bytes grew as much as the files, this is data growth, not small files.
    if size_growth > 0 and size_growth >= 0.5 * file_growth:
        return []
    fb, ft = float(files.baseline), float(files.target)
    avg_before = float(size.baseline) / fb if size and size.baseline else None
    avg_after = float(size.target) / ft if size and size.target else None
    evidence: dict[str, object] = {
        "input.files": {
            "before": files.baseline,
            "after": files.target,
            "pct_change": round(file_growth, 1),
        }
    }
    if avg_before and avg_after:
        evidence["average_file_size_bytes"] = {
            "before": round(avg_before),
            "after": round(avg_after),
            "pct_change": round((avg_after - avg_before) / avg_before * 100.0, 1),
        }
    return [
        Suspect(
            rule="small_files",
            title=f"The input has {file_growth:.0f}% more files for about the same data",
            confidence=ctx.confidence(0.7),
            explained_share=None,
            evidence=evidence,
            fixes=[
                "Run OPTIMIZE on the input table to compact small files.",
                "Enable auto compaction and optimized writes on the writer.",
                "Check whether an upstream job started writing many small batches.",
            ],
            category="data",
        )
    ]
