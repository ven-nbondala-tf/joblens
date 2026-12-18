"""Post a report to a Slack incoming webhook or a generic webhook.

The webhook URL is a secret. It is never logged and never put in an error message.
"""

from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

from ..models import Report
from .render_markdown import render_markdown

log = logging.getLogger("joblens")


def _check_url(url: str) -> None:
    p = urlparse(url)
    local = p.hostname in ("localhost", "127.0.0.1")
    if p.scheme != "https" and not (p.scheme == "http" and local):
        raise ValueError("The webhook URL must start with https://")
    if not p.hostname:
        raise ValueError("The webhook URL has no host")


def _post(url: str, payload: dict[str, object], timeout: float = 10.0) -> int:
    body = json.dumps(payload).encode()
    req = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    for attempt in (1, 2):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - checked above
                return int(resp.status)
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt == 1:
                time.sleep(min(float(e.headers.get("Retry-After", "1") or 1), 5.0))
                continue
            raise
    return 0  # pragma: no cover


def send(
    r: Report,
    *,
    slack_webhook: str | None = None,
    webhook_url: str | None = None,
    only_if_regressed: bool = True,
) -> bool:
    """Send the report. Returns False when nothing was sent (not regressed, or no URL)."""
    if only_if_regressed and r.status != "regressed":
        return False
    sent = False
    if slack_webhook:
        _check_url(slack_webhook)
        _post(slack_webhook, {"text": render_markdown(r, "slack")})
        sent = True
    if webhook_url:
        _check_url(webhook_url)
        _post(
            webhook_url,
            {"text": render_markdown(r, "github"), "status": r.status, "report": r.to_dict()},
        )
        sent = True
    return sent
