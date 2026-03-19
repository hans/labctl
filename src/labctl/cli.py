"""Click CLI for labctl."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

import click
import requests

API_BASE = "http://localhost:8450"


def _api(method: str, path: str, **kwargs) -> requests.Response:
    url = f"{API_BASE}{path}"
    try:
        resp = getattr(requests, method)(url, **kwargs)
        resp.raise_for_status()
        return resp
    except requests.ConnectionError:
        click.echo("error: labctl server is not running. Start it with: labctl serve", err=True)
        sys.exit(1)
    except requests.HTTPError as e:
        msg = e.response.json().get("detail", str(e)) if e.response else str(e)
        click.echo(f"error: {msg}", err=True)
        sys.exit(1)


def _vscode_uri(script_path: str) -> str:
    colon = script_path.find(":")
    if colon > 0:
        host, path = script_path[:colon], script_path[colon + 1:]
        return f"vscode://vscode-remote/ssh-remote+{host}{path}"
    return f"vscode://file{script_path}"


def _status_icon(status: str) -> str:
    return {
        "pending": "⏸",
        "computing": "⏳",
        "waiting-on-claude": "🤖",
        "waiting-on-me": "🔴",
        "blocked": "🚫",
        "done": "✅",
        "failed": "❌",
    }.get(status, "?")


def _fmt_task_row(t: dict) -> str:
    icon = _status_icon(t.get("status", ""))
    return f"{icon} {t['id']:<35} {t['name']:<45} [{t.get('status', '?')}]"


# ---------------------------------------------------------------------------
# CLI group
# ---------------------------------------------------------------------------

@click.group()
def cli() -> None:
    """labctl — research task orchestrator."""


# ---------------------------------------------------------------------------
# init
# ---------------------------------------------------------------------------

@cli.command()
def init() -> None:
    """Initialize labctl: create ~/.labctl/, DB, config, and Claude Code integration."""
    from labctl import db
    from labctl.hooks import write_claude_integration

    db.init_db()
    click.echo(f"✓ Initialized database at {db.DB_PATH}")

    config_path = db.LABCTL_DIR / "config.toml"
    if not config_path.exists():
        example = Path(__file__).parent.parent.parent.parent / "config.example.toml"
        if not example.exists():
            # Try relative to package
            example = Path(__file__).parent.parent.parent / "config.example.toml"
        if example.exists():
            shutil.copy(example, config_path)
        else:
            config_path.write_text(_default_config())
        click.echo(f"✓ Created config at {config_path}")
        click.echo(f"  Edit it to set your ntfy topic: {config_path}")
    else:
        click.echo(f"  Config already exists: {config_path}")

    write_claude_integration()
    click.echo("")
    click.echo("Done! Next steps:")
    click.echo("  1. Edit ~/.labctl/config.toml (set ntfy_topic)")
    click.echo("  2. labctl serve   # start the server (keep in a tmux tab)")
    click.echo("  3. labctl add 'My first task' --project myproject")


def _default_config() -> str:
    return """\
[server]
host = "127.0.0.1"
port = 8450

[notifications]
enabled = false
ntfy_topic = ""
ntfy_server = "https://ntfy.sh"
notify_on = ["waiting-on-me", "failed"]
include_last_log = true

[dashboard]
refresh_interval_seconds = 5
default_project = ""
timezone = "America/Los_Angeles"

[reports]
artifact_embed_mode = "base64"
default_format = "html"
keep_days = 30

[cleanup]
archive_done_after_hours = 24
"""


# ---------------------------------------------------------------------------
# serve
# ---------------------------------------------------------------------------

@cli.command()
@click.option("--host", default=None, help="Bind host (default from config)")
@click.option("--port", default=None, type=int, help="Port (default from config)")
def serve(host: str | None, port: int | None) -> None:
    """Start the labctl API server."""
    import tomllib

    config_path = Path.home() / ".labctl" / "config.toml"
    cfg: dict = {}
    if config_path.exists():
        with open(config_path, "rb") as f:
            cfg = tomllib.load(f).get("server", {})

    bind_host = host or cfg.get("host", "127.0.0.1")
    bind_port = port or cfg.get("port", 8450)

    # Check if already running
    try:
        resp = requests.get(f"http://{bind_host}:{bind_port}/tasks", timeout=2)
        if resp.ok:
            click.echo(f"labctl server already running at http://{bind_host}:{bind_port}")
            click.echo(f"Dashboard: http://{bind_host}:{bind_port}/dashboard")
            return
    except requests.RequestException:
        pass

    # Initialize DB if needed
    from labctl import db
    db.init_db()

    click.echo(f"Starting labctl server on http://{bind_host}:{bind_port}")
    click.echo(f"Dashboard: http://{bind_host}:{bind_port}/dashboard")
    click.echo("Press Ctrl+C to stop.")

    import uvicorn
    uvicorn.run(
        "labctl.server:app",
        host=bind_host,
        port=bind_port,
        log_level="warning",
    )


# ---------------------------------------------------------------------------
# add
# ---------------------------------------------------------------------------

@cli.command()
@click.argument("name")
@click.option("--project", "-p", required=True, help="Project name")
@click.option("--status", "-s", default="pending", help="Initial status")
@click.option("--tmux", default=None, help="tmux session name")
@click.option("--description", "-d", default=None, help="Task description")
@click.option("--source", default="cli", help="Source identifier")
@click.option("--depends-on", default=None, help="Comma-separated task IDs this depends on")
@click.option("--script", "script_path", default=None, help="Script/notebook path ([HOST:]ABSOLUTE_PATH)")
def add(name: str, project: str, status: str, tmux: str | None, description: str | None, source: str, depends_on: str | None, script_path: str | None) -> None:
    """Register a new task."""
    body: dict = {"name": name, "project": project, "status": status, "source": source}
    if tmux:
        body["tmux_session"] = tmux
    if description:
        body["description"] = description
    if depends_on:
        body["depends_on"] = [x.strip() for x in depends_on.split(",")]
    if script_path:
        body["script_path"] = script_path

    resp = _api("post", "/tasks", json=body)
    task = resp.json()
    click.echo(f"{task['id']}")


# ---------------------------------------------------------------------------
# status
# ---------------------------------------------------------------------------

@cli.command("status")
@click.argument("task_id")
@click.argument("new_status")
def set_status(task_id: str, new_status: str) -> None:
    """Update a task's status."""
    resp = _api("patch", f"/tasks/{task_id}", json={"status": new_status})
    t = resp.json()
    click.echo(f"{t['id']} → {t['status']}")


# ---------------------------------------------------------------------------
# done
# ---------------------------------------------------------------------------

@cli.command()
@click.argument("task_id")
def done(task_id: str) -> None:
    """Mark a task as done."""
    resp = _api("patch", f"/tasks/{task_id}", json={"status": "done"})
    t = resp.json()
    click.echo(f"✅ {t['id']} marked done")


# ---------------------------------------------------------------------------
# log
# ---------------------------------------------------------------------------

@cli.command()
@click.argument("task_id")
@click.argument("message")
@click.option("--source", default="cli")
def log(task_id: str, message: str, source: str) -> None:
    """Append a log entry to a task."""
    _api("post", f"/tasks/{task_id}/log", json={"content": message, "source": source})
    click.echo(f"Logged to {task_id}")


# ---------------------------------------------------------------------------
# artifact
# ---------------------------------------------------------------------------

@cli.command()
@click.argument("task_id")
@click.argument("artifact_type", metavar="TYPE")
@click.argument("path_or_text")
@click.option("--description", "-d", default=None)
def artifact(task_id: str, artifact_type: str, path_or_text: str, description: str | None) -> None:
    """Attach an artifact (plot, text, file, table) to a task.

    TYPE is one of: plot, text, file, table

    PATH_OR_TEXT is a file path for plot/file types, or inline text for text/table types.
    """
    body: dict = {"artifact_type": artifact_type}
    if artifact_type in ("plot", "file"):
        body["path"] = str(Path(path_or_text).resolve())
    else:
        body["content"] = path_or_text
    if description:
        body["description"] = description

    _api("post", f"/tasks/{task_id}/artifacts", json=body)
    click.echo(f"Attached {artifact_type} to {task_id}")


# ---------------------------------------------------------------------------
# ls
# ---------------------------------------------------------------------------

@cli.command("ls")
@click.option("--project", "-p", default=None)
@click.option("--status", "-s", default=None, help="Comma-separated statuses to filter")
@click.option("--all", "show_all", is_flag=True, help="Include done and failed tasks")
@click.option("--json", "as_json", is_flag=True)
@click.option("--archived", is_flag=True, help="Include archived tasks")
def list_tasks(project: str | None, status: str | None, show_all: bool, as_json: bool, archived: bool) -> None:
    """List tasks (default: excludes done/failed/archived)."""
    params: dict = {}
    if project:
        params["project"] = project
    if archived:
        params["include_archived"] = "true"

    if status:
        params["status"] = status
    elif not show_all:
        params["status"] = "pending,computing,waiting-on-claude,waiting-on-me,blocked"

    resp = _api("get", "/tasks", params=params)
    tasks = resp.json()

    if as_json:
        click.echo(json.dumps(tasks, indent=2))
        return

    if not tasks:
        click.echo("No tasks found.")
        return

    for t in tasks:
        click.echo(_fmt_task_row(t))


# ---------------------------------------------------------------------------
# show
# ---------------------------------------------------------------------------

@cli.command()
@click.argument("task_id")
def show(task_id: str) -> None:
    """Show task details, events, and artifacts."""
    resp = _api("get", f"/tasks/{task_id}")
    t = resp.json()

    icon = _status_icon(t.get("status", ""))
    click.echo(f"\n{icon} {t['id']}  [{t.get('status', '?')}]")
    click.echo(f"   Name: {t['name']}")
    click.echo(f"   Project: {t['project']}")
    if t.get("description"):
        click.echo(f"   Desc: {t['description']}")
    if t.get("tmux_session"):
        click.echo(f"   tmux: {t['tmux_session']}")
    if t.get("session_id"):
        click.echo(f"   session_id: {t['session_id']}")
    if t.get("script_path"):
        click.echo(f"   script: {t['script_path']}")
        click.echo(f"   vscode: {_vscode_uri(t['script_path'])}")
    if t.get("depends_on"):
        click.echo(f"   Depends on: {', '.join(t['depends_on'])}")
    click.echo(f"   Created: {t['created_at']}")
    click.echo(f"   Updated: {t['updated_at']}")

    events = t.get("events", [])
    if events:
        click.echo("\n   Timeline:")
        for e in events[-20:]:
            if e["event_type"] == "status_change":
                click.echo(f"   {e['timestamp']}  {e.get('old_status') or '(new)'} → {e['new_status']}")
            elif e["event_type"] == "log":
                click.echo(f"   {e['timestamp']}  [log] {(e.get('content') or '')[:80]}")
            elif e["event_type"] == "artifact":
                click.echo(f"   {e['timestamp']}  [artifact] {e.get('content', '')}")

    artifacts = t.get("artifacts", [])
    if artifacts:
        click.echo(f"\n   Artifacts ({len(artifacts)}):")
        for a in artifacts:
            loc = a.get("path") or f"inline ({len(a.get('content') or '')} chars)"
            click.echo(f"   - [{a['artifact_type']}] {a.get('description') or ''} — {loc}")

    click.echo("")


# ---------------------------------------------------------------------------
# open
# ---------------------------------------------------------------------------

@cli.command("open")
@click.argument("task_id")
def open_task(task_id: str) -> None:
    """Open a task's script or notebook in VSCode via vscode:// URI."""
    resp = _api("get", f"/tasks/{task_id}")
    t = resp.json()
    script_path = t.get("script_path")
    if not script_path:
        click.echo(f"Task {task_id} has no script_path set.", err=True)
        click.echo("Set it with: labctl add --script HOST:/path/to/script.py", err=True)
        sys.exit(1)
    uri = _vscode_uri(script_path)
    click.echo(uri)
    click.launch(uri)


# ---------------------------------------------------------------------------
# report
# ---------------------------------------------------------------------------

@cli.command()
@click.option("--project", "-p", default=None)
@click.option("--status", "-s", default=None, help="Comma-separated statuses")
@click.option("--since", default=None, help="ISO 8601 timestamp")
@click.option("--task-ids", default=None, help="Comma-separated task IDs")
@click.option("--format", "fmt", default="html", type=click.Choice(["html", "markdown"]))
@click.option("--open", "open_browser", is_flag=True, help="Open report in browser when done")
def report(project: str | None, status: str | None, since: str | None, task_ids: str | None, fmt: str, open_browser: bool) -> None:
    """Generate a batch report."""
    body: dict = {"format": fmt}
    if task_ids:
        body["task_ids"] = [x.strip() for x in task_ids.split(",")]
    if project:
        body["project"] = project
    if status:
        body["statuses"] = [s.strip() for s in status.split(",")]
    if since:
        body["since"] = since

    resp = _api("post", "/reports", json=body)
    result = resp.json()

    click.echo(f"Report generated: {result['report_path']}")
    click.echo(f"URL: {result['report_url']}")
    click.echo(f"Tasks: {result['task_count']}")

    if open_browser:
        webbrowser.open(result["report_url"])


# ---------------------------------------------------------------------------
# run (command wrapper)
# ---------------------------------------------------------------------------

@cli.command(context_settings={"ignore_unknown_options": True, "allow_extra_args": True})
@click.argument("command", nargs=-1, required=True)
@click.option("--name", "-n", required=True, help="Task name")
@click.option("--project", "-p", required=True, help="Project name")
@click.option("--tmux", default=None)
@click.option("--source", default="cli")
def run(command: tuple[str, ...], name: str, project: str, tmux: str | None, source: str) -> None:
    """Register a task, run a command, and update status on exit.

    Example: labctl run --name "Ganong summary" --project barakeet -- python ganong.py
    """
    # Auto-detect script path from command args
    script_path: str | None = None
    for arg in command:
        p = Path(arg)
        if p.suffix in (".py", ".ipynb"):
            script_path = str(p.resolve())
            break

    # Register
    body: dict = {"name": name, "project": project, "status": "computing", "source": source}
    if tmux:
        body["tmux_session"] = tmux
    if script_path:
        body["script_path"] = script_path

    resp = _api("post", "/tasks", json=body)
    task_id = resp.json()["id"]
    click.echo(f"Task: {task_id}")
    click.echo(f"Running: {' '.join(command)}")

    start = time.time()
    try:
        env = os.environ.copy()
        env["LABCTL_TASK_ID"] = task_id
        result = subprocess.run(list(command), env=env)
        elapsed = time.time() - start
        exit_code = result.returncode
    except FileNotFoundError as e:
        click.echo(f"error: {e}", err=True)
        _api("patch", f"/tasks/{task_id}", json={"status": "failed", "source": source})
        _api("post", f"/tasks/{task_id}/log", json={"content": f"Command not found: {command[0]}", "source": source})
        sys.exit(1)

    if exit_code == 0:
        _api("patch", f"/tasks/{task_id}", json={"status": "done", "source": source})
        _api("post", f"/tasks/{task_id}/log", json={
            "content": f"Completed in {elapsed:.1f}s (exit 0)",
            "source": source,
        })
        click.echo(f"✅ Done in {elapsed:.1f}s")
    else:
        _api("patch", f"/tasks/{task_id}", json={"status": "failed", "source": source})
        _api("post", f"/tasks/{task_id}/log", json={
            "content": f"Failed after {elapsed:.1f}s (exit {exit_code})",
            "source": source,
        })
        click.echo(f"❌ Failed (exit {exit_code}) after {elapsed:.1f}s", err=True)
        sys.exit(exit_code)


# ---------------------------------------------------------------------------
# prune
# ---------------------------------------------------------------------------

@cli.command()
@click.option("--days", default=None, type=int, help="Delete reports older than N days (default: from config, or 30)")
@click.option("--dry-run", is_flag=True, help="Show what would be deleted without deleting")
def prune(days: int | None, dry_run: bool) -> None:
    """Delete old reports and show orphaned artifact paths.

    Reports older than --days days are deleted. Orphaned artifact paths
    (registered in the DB but missing from disk) are listed but not deleted.
    """
    import tomllib
    from labctl import db as db_module
    from labctl.report import prune_old_reports

    # Resolve keep_days
    if days is None:
        config_path = db_module.LABCTL_DIR / "config.toml"
        cfg: dict = {}
        if config_path.exists():
            with open(config_path, "rb") as f:
                cfg = tomllib.load(f).get("reports", {})
        days = cfg.get("keep_days", 30)

    # Prune reports
    if days <= 0:
        click.echo("keep_days is 0 — no reports deleted (keeping forever).")
    else:
        if dry_run:
            from datetime import datetime, timezone
            cutoff = datetime.now(timezone.utc).timestamp() - days * 86400
            to_delete = [
                p.name for p in db_module.REPORTS_DIR.iterdir()
                if p.suffix in (".html", ".md") and p.stat().st_mtime < cutoff
            ]
            if to_delete:
                click.echo(f"Would delete {len(to_delete)} report(s) (--dry-run):")
                for name in sorted(to_delete):
                    click.echo(f"  {name}")
            else:
                click.echo(f"No reports older than {days} days to delete.")
        else:
            deleted = prune_old_reports(days)
            if deleted:
                click.echo(f"Deleted {len(deleted)} report(s):")
                for name in sorted(deleted):
                    click.echo(f"  {name}")
            else:
                click.echo(f"No reports older than {days} days to delete.")

    # Orphaned artifacts
    orphans = db_module.get_orphaned_artifacts()
    if orphans:
        click.echo(f"\nOrphaned artifact paths ({len(orphans)} — files missing from disk):")
        for o in orphans:
            desc = f"  ({o['description']})" if o.get("description") else ""
            click.echo(f"  {o['path']}  [task: {o['task_id']}]{desc}")
    else:
        click.echo("\nNo orphaned artifact paths.")


# ---------------------------------------------------------------------------
# hook (for Claude Code hooks)
# ---------------------------------------------------------------------------

@cli.command("hook")
@click.argument("subcommand", type=click.Choice(["plan-start", "needs-input", "session-end"]))
def hook_cmd(subcommand: str) -> None:
    """Internal: called by Claude Code hooks. Not for direct use."""
    from labctl.hooks import run_hook
    run_hook(subcommand)
