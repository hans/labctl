"""Batch report generation for labctl."""

from __future__ import annotations

import base64
import re
import tomllib
from datetime import datetime, timezone
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from labctl import db

_CONFIG_PATH = Path.home() / ".labctl" / "config.toml"


def _load_reports_config() -> dict:
    if _CONFIG_PATH.exists():
        with open(_CONFIG_PATH, "rb") as f:
            return tomllib.load(f).get("reports", {})
    return {}


def prune_old_reports(keep_days: int) -> list[str]:
    """Delete report files older than keep_days days. Returns list of deleted filenames."""
    if keep_days <= 0:
        return []
    cutoff = datetime.now(timezone.utc).timestamp() - keep_days * 86400
    deleted: list[str] = []
    for p in db.REPORTS_DIR.iterdir():
        if p.suffix in (".html", ".md") and p.stat().st_mtime < cutoff:
            p.unlink()
            deleted.append(p.name)
    return deleted


def _format_duration(created_at: str, updated_at: str | None = None) -> str:
    try:
        created = datetime.fromisoformat(created_at)
        end = datetime.fromisoformat(updated_at) if updated_at else datetime.now(timezone.utc)
        diff = int((end - created).total_seconds())
        if diff < 60:
            return f"{diff}s"
        m, s = divmod(diff, 60)
        if m < 60:
            return f"{m}m {s}s"
        h, m = divmod(m, 60)
        return f"{h}h {m}m"
    except (ValueError, TypeError):
        return "?"


def _embed_image(path: str) -> str | None:
    """Return a base64 data URI for an image file, or None if not readable."""
    p = Path(path)
    if not p.exists():
        return None
    suffix = p.suffix.lower()
    mime = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
            ".svg": "image/svg+xml", ".gif": "image/gif"}.get(suffix, "image/png")
    data = base64.b64encode(p.read_bytes()).decode()
    return f"data:{mime};base64,{data}"


def _vscode_uri(script_path: str | None) -> str | None:
    if not script_path:
        return None
    colon = script_path.find(":")
    if colon > 0 and not script_path.startswith("/"):
        host = script_path[:colon]
        path = script_path[colon + 1:]
        return f"vscode://vscode-remote/ssh-remote+{host}{path}"
    return f"vscode://file{script_path}"


def _task_to_report_dict(task: dict) -> dict:
    events = db.get_events(task["id"])
    artifacts = db.get_artifacts(task["id"])

    # Enrich artifacts with base64 images
    rich_artifacts = []
    for a in artifacts:
        a = dict(a)
        if a["artifact_type"] == "plot" and a.get("path"):
            a["data_uri"] = _embed_image(a["path"])
        else:
            a["data_uri"] = None
        rich_artifacts.append(a)

    # Last log entry
    log_events = [e for e in events if e["event_type"] == "log" and e.get("content")]
    last_log = log_events[-1]["content"] if log_events else None

    return {
        **task,
        "events": events,
        "artifacts": rich_artifacts,
        "last_log": last_log,
        "duration": _format_duration(task["created_at"], task.get("updated_at")),
        "vscode_uri": _vscode_uri(task.get("script_path")),
    }


def _to_markdown(tasks_data: list[dict], title: str) -> str:
    lines: list[str] = [f"# {title}", ""]

    # Decisions needed
    attention = [t for t in tasks_data if t.get("status") == "waiting-on-me"]
    if attention:
        lines += ["## Decisions Needed", ""]
        for t in attention:
            note = t.get("last_log") or t.get("description") or ""
            lines.append(f"- **{t['id']}**: {t['name']}. {note}")
        lines += [""]

    lines += ["## Task Details", ""]
    for t in tasks_data:
        lines += [
            f"### {t['id']}: {t['name']}",
            f"Status: {t['status']} | Duration: {t['duration']} | Source: {t.get('source') or 'unknown'}",
            "",
            "Timeline:",
        ]
        for e in t["events"]:
            if e["event_type"] == "status_change":
                lines.append(f"  {e['timestamp']}: {e.get('old_status') or '(new)'} → {e['new_status']}")
            elif e["event_type"] == "log":
                lines.append(f"  {e['timestamp']}: [log] {e.get('content', '')[:120]}")
        lines.append("")

        log_events = [e for e in t["events"] if e["event_type"] == "log" and e.get("content")]
        if log_events:
            lines.append("Log:")
            for e in log_events:
                lines.append(f"> {e['content']}")
            lines.append("")

        if t["artifacts"]:
            lines.append("Artifacts:")
            for a in t["artifacts"]:
                desc = a.get("description") or a["artifact_type"]
                if a.get("path"):
                    lines.append(f"[{a['artifact_type']}: {desc}] ({a['path']})")
                else:
                    lines.append(f"[{a['artifact_type']}: {desc}]")
                    if a.get("content"):
                        lines.append(f"> {a['content'][:200]}")
            lines.append("")

        lines.append("---")
        lines.append("")

    return "\n".join(lines)


def generate_report(tasks: list[dict], fmt: str = "html") -> dict:
    tasks_data = [_task_to_report_dict(t) for t in tasks]

    # Build title
    projects = sorted({t["project"] for t in tasks})
    project_str = ", ".join(projects)
    now = datetime.now(timezone.utc)
    title = f"Batch Report: {project_str} — {now.strftime('%B %-d, %Y %H:%M')} UTC"

    markdown = _to_markdown(tasks_data, title)

    # Generate filename
    slug = re.sub(r"[^a-z0-9]+", "-", project_str.lower())
    filename = f"{now.strftime('%Y-%m-%d-%H%M')}-{slug}.html"
    report_path = db.REPORTS_DIR / filename

    if fmt == "html":
        env = Environment(
            loader=FileSystemLoader(Path(__file__).parent / "templates"),
            autoescape=True,
        )
        template = env.get_template("report.html")
        html = template.render(
            title=title,
            tasks=tasks_data,
            markdown=markdown,
            generated_at=now.isoformat(),
            attention_tasks=[t for t in tasks_data if t.get("status") == "waiting-on-me"],
        )
        report_path.write_text(html, encoding="utf-8")
    else:
        report_path = report_path.with_suffix(".md")
        report_path.write_text(markdown, encoding="utf-8")

    # Auto-prune old reports if configured
    keep_days = _load_reports_config().get("keep_days", 0)
    prune_old_reports(keep_days)

    return {
        "report_url": f"http://localhost:8450/reports/{report_path.name}",
        "report_path": str(report_path),
        "task_count": len(tasks),
        "markdown": markdown,
    }
