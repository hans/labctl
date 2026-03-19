"""Claude Code hook integration for labctl.

Hooks are shell commands triggered by Claude Code events (PreToolUse, PostToolUse, Stop).
This module handles hook logic and generates the required configuration.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

CLAUDE_DIR = Path.home() / ".claude"
COMMANDS_DIR = CLAUDE_DIR / "commands"
SETTINGS_PATH = CLAUDE_DIR / "settings.json"
LABCTL_DIR = Path.home() / ".labctl"
SESSIONS_DIR = LABCTL_DIR / "sessions"


# ---------------------------------------------------------------------------
# Hook logic (called at runtime by Claude Code)
# ---------------------------------------------------------------------------

def _get_session_id() -> str | None:
    return os.environ.get("CLAUDE_SESSION_ID")


def _session_file(session_id: str) -> Path:
    return SESSIONS_DIR / session_id


def _get_session_task(session_id: str) -> str | None:
    f = _session_file(session_id)
    return f.read_text().strip() if f.exists() else None


def _save_session_task(session_id: str, task_id: str) -> None:
    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    _session_file(session_id).write_text(task_id)


def _infer_project() -> str:
    """Infer project name from git remote or directory name."""
    try:
        result = subprocess.run(
            ["git", "remote", "get-url", "origin"],
            capture_output=True, text=True, timeout=3,
        )
        if result.returncode == 0:
            url = result.stdout.strip()
            # Extract basename, strip .git
            name = re.sub(r"\.git$", "", url.split("/")[-1])
            if name:
                return re.sub(r"[^a-z0-9-]", "-", name.lower()).strip("-")
    except (subprocess.TimeoutExpired, FileNotFoundError):
        pass
    return Path.cwd().name.lower().replace(" ", "-")


def _infer_task_name() -> str:
    """Try to infer a task name from CLAUDE_TASK_DESCRIPTION or fallback."""
    desc = os.environ.get("CLAUDE_TASK_DESCRIPTION", "").strip()
    if desc:
        return desc[:100]
    # Fallback: use tool input if available
    tool_input = os.environ.get("CLAUDE_TOOL_INPUT", "").strip()
    if tool_input:
        try:
            data = json.loads(tool_input)
            return str(data.get("description", data.get("prompt", "")))[:100] or "Claude session"
        except (json.JSONDecodeError, AttributeError):
            pass
    return "Claude session"


def _api_post(path: str, body: dict) -> dict | None:
    import urllib.request
    import urllib.error
    url = f"http://localhost:8450{path}"
    data = json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=3) as resp:
            return json.loads(resp.read())
    except (urllib.error.URLError, json.JSONDecodeError):
        return None


def _api_patch(path: str, body: dict) -> dict | None:
    import urllib.request
    import urllib.error
    url = f"http://localhost:8450{path}"
    data = json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="PATCH")
    try:
        with urllib.request.urlopen(req, timeout=3) as resp:
            return json.loads(resp.read())
    except (urllib.error.URLError, json.JSONDecodeError):
        return None


def run_hook(subcommand: str) -> None:
    """Dispatch hook by subcommand name."""
    session_id = _get_session_id()
    if not session_id:
        # Not running inside Claude Code — silently do nothing
        return

    if subcommand == "plan-start":
        _hook_plan_start(session_id)
    elif subcommand == "needs-input":
        _hook_needs_input(session_id)
    elif subcommand == "session-end":
        _hook_session_end(session_id)


def _hook_plan_start(session_id: str) -> None:
    """Create a task for this session if one doesn't exist yet."""
    if _get_session_task(session_id):
        return  # already have a task for this session

    project = _infer_project()
    name = _infer_task_name() or "Claude session"

    result = _api_post("/tasks", {
        "name": name,
        "project": project,
        "status": "computing",
        "source": "claude-code",
        "session_id": session_id,
    })
    if result and result.get("id"):
        _save_session_task(session_id, result["id"])
        # Print to stderr so it shows in Claude's output without disrupting tool output
        print(f"[labctl] task: {result['id']}", file=sys.stderr)


def _hook_needs_input(session_id: str) -> None:
    """Flip session task to waiting-on-me when Claude asks for input."""
    task_id = _get_session_task(session_id)
    if not task_id:
        return
    _api_patch(f"/tasks/{task_id}", {"status": "waiting-on-me", "source": "claude-code"})


def _hook_session_end(session_id: str) -> None:
    """On Claude stop, set task to waiting-on-me if still in active state."""
    task_id = _get_session_task(session_id)
    if not task_id:
        return
    # Only transition from active states (don't override done/failed)
    active = {"computing", "waiting-on-claude", "pending", "blocked"}
    import urllib.request
    import urllib.error
    try:
        with urllib.request.urlopen(f"http://localhost:8450/tasks/{task_id}", timeout=3) as resp:
            task = json.loads(resp.read())
        if task.get("status") in active:
            _api_patch(f"/tasks/{task_id}", {"status": "waiting-on-me", "source": "claude-code"})
    except (urllib.error.URLError, json.JSONDecodeError):
        pass


# ---------------------------------------------------------------------------
# labctl init: generate Claude Code integration files
# ---------------------------------------------------------------------------

SKILL_CONTENT = """\
# labctl — task tracking

Use the `labctl` CLI to register and track analysis tasks in the current session.

## Starting a task
When you begin work on a new analysis or coding task, register it:
```bash
TASK_ID=$(labctl add "DESCRIPTION_OF_TASK" --project PROJECT_NAME --status waiting-on-claude --source claude-code)
echo "Task: $TASK_ID"
```

To infer the project name from git:
```bash
PROJECT=$(git remote get-url origin 2>/dev/null | sed 's/.*\\///' | sed 's/\\.git//' || basename "$PWD")
```

## Checking for assigned tasks
Before starting work, check if there are tasks waiting:
```bash
labctl ls --status waiting-on-claude --json
```

## Updating status
```bash
# When you need user input or review:
labctl status $TASK_ID waiting-on-me

# When done:
labctl done $TASK_ID
```

## Logging progress
```bash
labctl log $TASK_ID "Completed analysis of 8/10 subjects"
```

## Attaching results
```bash
# Plot file:
labctl artifact $TASK_ID plot /path/to/figure.png --description "Population results"

# Text summary:
labctl artifact $TASK_ID text "6/10 subjects show significant effect (p < 0.01)"
```

## Session state
Your current session task ID is stored at:
`~/.labctl/sessions/$CLAUDE_SESSION_ID`

Check it with:
```bash
cat ~/.labctl/sessions/$CLAUDE_SESSION_ID 2>/dev/null
```
"""

REPORT_SKILL_CONTENT = """\
# labctl-report — generate report and interpret results

Infer the current project name, generate an HTML report, read task artifacts,
write a scientific interpretation, and attach it.

## Steps

1. Infer the project name from git:
```bash
PROJECT=$(git remote get-url origin 2>/dev/null | sed 's/.*\\///' | sed 's/\\.git//' || basename "$PWD")
```

2. List tasks to find IDs:
```bash
labctl ls --project $PROJECT
```

3. Read artifacts from each task:
```bash
labctl show <task-id>   # repeat for each task
```

4. Generate the HTML report:
```bash
labctl report --project $PROJECT --format html
```

5. Write a 3–4 sentence scientific interpretation of the results based on
   the text artifacts you read. It should cover the key quantitative findings
   and any implications for downstream analysis.

6. Attach the interpretation to the most recently completed or summary task:
```bash
labctl artifact <task-id> text "<interpretation>" -d "Claude interpretation"
```

7. Print only the interpretation text, nothing else.
"""

HOOKS_CONFIG = {
    "hooks": {
        "PreToolUse": [
            {
                "matcher": "EnterPlanMode",
                "hooks": [
                    {
                        "type": "command",
                        "command": "labctl hook plan-start",
                    }
                ],
            }
        ],
        "PostToolUse": [
            {
                "matcher": "AskUserQuestion",
                "hooks": [
                    {
                        "type": "command",
                        "command": "labctl hook needs-input",
                    }
                ],
            }
        ],
        "Stop": [
            {
                "hooks": [
                    {
                        "type": "command",
                        "command": "labctl hook session-end",
                    }
                ],
            }
        ],
    }
}


def write_claude_integration() -> None:
    """Generate ~/.claude/commands/labctl.md and patch ~/.claude/settings.json."""
    import click

    # Write skill file
    COMMANDS_DIR.mkdir(parents=True, exist_ok=True)
    skill_path = COMMANDS_DIR / "labctl.md"
    skill_path.write_text(SKILL_CONTENT)
    click.echo(f"✓ Wrote Claude Code skill: {skill_path}")

    report_skill_path = COMMANDS_DIR / "labctl-report.md"
    report_skill_path.write_text(REPORT_SKILL_CONTENT)
    click.echo(f"✓ Wrote Claude Code skill: {report_skill_path}")

    # Patch settings.json
    existing: dict = {}
    if SETTINGS_PATH.exists():
        try:
            existing = json.loads(SETTINGS_PATH.read_text())
        except json.JSONDecodeError:
            pass

    merged = _merge_hooks(existing, HOOKS_CONFIG)
    SETTINGS_PATH.write_text(json.dumps(merged, indent=2))
    click.echo(f"✓ Patched Claude Code settings: {SETTINGS_PATH}")


def _merge_hooks(existing: dict, new_hooks: dict) -> dict:
    """Merge hook config into existing settings without clobbering other hooks."""
    result = dict(existing)
    existing_hooks: dict = result.get("hooks", {})

    for event, new_entries in new_hooks.get("hooks", {}).items():
        if event not in existing_hooks:
            existing_hooks[event] = []

        # Avoid duplicating labctl hooks
        existing_commands = {
            h.get("command", "")
            for entry in existing_hooks[event]
            for h in entry.get("hooks", [])
        }
        for entry in new_entries:
            entry_commands = {h.get("command", "") for h in entry.get("hooks", [])}
            if not entry_commands.intersection(existing_commands):
                existing_hooks[event].append(entry)

    result["hooks"] = existing_hooks
    return result


# ---------------------------------------------------------------------------
# Entry point for labctl-hook script
# ---------------------------------------------------------------------------

def main() -> None:
    """Entry point for the labctl-hook command."""
    if len(sys.argv) < 2:
        print("Usage: labctl-hook <plan-start|needs-input|session-end>", file=sys.stderr)
        sys.exit(1)
    run_hook(sys.argv[1])
