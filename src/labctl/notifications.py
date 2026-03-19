"""ntfy.sh push notification integration."""

from __future__ import annotations

import tomllib
from pathlib import Path

import requests

CONFIG_PATH = Path.home() / ".labctl" / "config.toml"


def _load_config() -> dict:
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH, "rb") as f:
            return tomllib.load(f)
    return {}


def send_notification(task: dict, new_status: str) -> bool:
    """Send an ntfy push notification for a status transition. Returns True if sent."""
    cfg = _load_config()
    notif = cfg.get("notifications", {})

    if not notif.get("enabled", False):
        return False

    notify_on: list[str] = notif.get("notify_on", ["waiting-on-me", "failed"])
    if new_status not in notify_on:
        return False

    topic = notif.get("ntfy_topic", "")
    if not topic:
        return False

    server = notif.get("ntfy_server", "https://ntfy.sh").rstrip("/")
    url = f"{server}/{topic}"

    # Build notification content
    task_name = task.get("name", task["id"])
    task_id = task["id"]

    # Duration since creation
    duration_str = _format_duration(task)

    if new_status == "waiting-on-me":
        title = f"labctl: {task_id} needs review"
        body = f'"{task_name}" finished ({duration_str}).'
        tags = "microscope"
        priority = "default"
    else:  # failed
        title = f"⚠️ labctl: {task_id} FAILED"
        body = f'"{task_name}" failed after {duration_str}.'
        tags = "warning"
        priority = "high"

    if notif.get("include_last_log", True) and task.get("last_log"):
        body += f'\nLast log: "{task["last_log"]}"'

    headers = {
        "Title": title,
        "Tags": tags,
        "Priority": priority,
    }

    try:
        resp = requests.post(url, data=body.encode(), headers=headers, timeout=5)
        return resp.ok
    except requests.RequestException:
        return False


def _format_duration(task: dict) -> str:
    from datetime import datetime, timezone

    try:
        created = datetime.fromisoformat(task["created_at"])
        now = datetime.now(timezone.utc)
        diff = int((now - created).total_seconds())
        if diff < 60:
            return f"{diff}s"
        m, s = divmod(diff, 60)
        if m < 60:
            return f"{m}m {s}s"
        h, m = divmod(m, 60)
        return f"{h}h {m}m"
    except (KeyError, ValueError):
        return "?"
