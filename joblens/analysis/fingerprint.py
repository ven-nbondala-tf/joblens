"""Turn SQL text into a stable fingerprint so the same statement matches across runs."""

from __future__ import annotations

import hashlib
import re

_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.S)
_LINE_COMMENT = re.compile(r"--[^\n]*")
# Single or double quoted strings, with backslash escapes and doubled quotes (Spark accepts both).
_STRING = re.compile(r"'(?:[^'\\]|\\.|'')*'|\"(?:[^\"\\]|\\.|\"\")*\"", re.S)
_NUMBER = re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?(?:e[+-]?\d+)?(?![\w.])", re.I)
_IN_LIST = re.compile(r"\bin\s*\(\s*(?:\?\s*,\s*)*\?\s*\)", re.I)
_VALUES = re.compile(r"\bvalues\s*(?:\(\s*(?:\?\s*,\s*)*\?\s*\)\s*,?\s*)+", re.I)
_TMP = re.compile(r"\b(?:tmp|temp|_tmp)_?[0-9a-f]{6,}\b", re.I)
_UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
_WS = re.compile(r"\s+")
_PUNCT = re.compile(r"\s*([=<>!(),+*/%|])\s*")


def normalize(sql: str) -> str:
    """Lower case, no comments, literals replaced by ?, IN and VALUES lists collapsed."""
    s = _BLOCK_COMMENT.sub(" ", sql)
    s = _LINE_COMMENT.sub(" ", s)
    s = _UUID.sub("?", s)
    s = _STRING.sub("?", s)
    s = _NUMBER.sub("?", s)
    s = _TMP.sub("tmp_?", s)
    s = _IN_LIST.sub("in (?)", s)
    s = _VALUES.sub("values (?) ", s)
    s = _WS.sub(" ", s).strip().rstrip(";").strip().lower()
    return _PUNCT.sub(r"\1", s)


def fingerprint(sql: str) -> str:
    return hashlib.sha1(normalize(sql).encode("utf-8")).hexdigest()[:12]  # noqa: S324


def safe_preview(sql: str, limit: int = 160) -> str | None:
    """Normalized text for display, or None if a literal might still be in it.

    A quote left after normalization means a string was not recognized (for example an
    unterminated one), so nothing from the statement is shown.
    """
    text = normalize(sql)
    if "'" in text or '"' in text:
        return None
    return text[:limit]
