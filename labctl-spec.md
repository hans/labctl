# labctl — Research Task Orchestrator

## Project spec for Claude Code

### What this is

A lightweight task orchestration and monitoring tool for a single researcher running parallel analysis workstreams on a remote Linux server. The user runs data analyses via snakemake pipelines, Jupyter notebooks, Python scripts in tmux sessions, and Claude Code — often 5-10 things in parallel. They need to know what's running, what finished, what needs their attention, and want to batch-review results rather than context-switching constantly.

This is NOT a workflow engine (snakemake already handles that). This is an **observability + attention management layer** that sits on top of existing tools.

### Core architecture

```
┌──────────────────────────────────────────────────────────┐
│  Remote Linux server                                     │
│                                                          │
│  ┌─────────────┐  ┌──────────┐  ┌───────────────────┐   │
│  │ snakemake   │  │ jupyter  │  │ Claude Code / CLI │   │
│  │ pipelines   │  │ notebooks│  │ sessions          │   │
│  └─────┬───────┘  └────┬─────┘  └────────┬──────────┘   │
│        │               │                 │               │
│        ▼               ▼                 ▼               │
│  ┌──────────────────────────────────────────────────┐    │
│  │              labctl REST API (FastAPI)            │    │
│  │              localhost:8450                       │    │
│  │                                                  │    │
│  │  POST /tasks          — register a task          │    │
│  │  PATCH /tasks/{id}    — update status/log        │    │
│  │  GET /tasks           — list tasks (filterable)  │    │
│  │  GET /tasks/{id}      — get task detail + log    │    │
│  │  DELETE /tasks/{id}   — archive a task           │    │
│  │  POST /tasks/{id}/log — append to task log       │    │
│  │  POST /reports        — generate batch report    │    │
│  │  GET /dashboard       — serve web dashboard      │    │
│  │                                                  │    │
│  │  SQLite DB: ~/.labctl/labctl.db                  │    │
│  │  Artifacts: ~/.labctl/artifacts/                  │    │
│  └──────────────────────────────────────────────────┘    │
│        │                                                 │
│        ▼                                                 │
│  ntfy.sh push notifications                              │
└──────────────────────────────────────────────────────────┘
```

### Tech stack

- **Python 3.10+** (assumed already on the server)
- **FastAPI + uvicorn** — API server
- **SQLite** — task database (via Python stdlib `sqlite3`, no ORM needed)
- **Click** — CLI (`labctl` command)
- **Jinja2** — HTML templating for dashboard and reports
- **requests** — ntfy.sh integration
- Single installable package: `pip install -e .` from the repo

No Docker, no Redis, no Postgres. This runs as a single process on the lab server.

### Data model

```sql
CREATE TABLE tasks (
    id TEXT PRIMARY KEY,              -- short readable ID, e.g. "barakeet-ganong-03"
    name TEXT NOT NULL,               -- human-readable name
    project TEXT NOT NULL,            -- project grouping, e.g. "barakeet", "ideal"
    status TEXT NOT NULL DEFAULT 'pending',
    -- status enum: pending | computing | waiting-on-claude | waiting-on-me | blocked | done | failed
    created_at TEXT NOT NULL,         -- ISO 8601
    updated_at TEXT NOT NULL,         -- ISO 8601
    source TEXT,                      -- what created this: "cli", "claude-code", "snakemake", "notebook", "api"
    depends_on TEXT,                  -- JSON array of task IDs this is blocked by
    tmux_session TEXT,                -- optional: tmux session name for reference
    description TEXT,                 -- optional: what this task is doing
    metadata TEXT                     -- optional: JSON blob for arbitrary data
);

CREATE TABLE task_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL REFERENCES tasks(id),
    timestamp TEXT NOT NULL,          -- ISO 8601
    event_type TEXT NOT NULL,         -- status_change | log | artifact | note
    old_status TEXT,                  -- for status_change events
    new_status TEXT,                  -- for status_change events
    content TEXT,                     -- log message, note text, artifact path, etc.
    source TEXT                       -- who/what triggered this event
);

CREATE TABLE artifacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL REFERENCES tasks(id),
    timestamp TEXT NOT NULL,
    artifact_type TEXT NOT NULL,      -- "plot", "table", "text", "file"
    path TEXT,                        -- file path on disk (for plots, data files)
    content TEXT,                     -- inline content (for text summaries, small tables)
    description TEXT
);
```

### API endpoints in detail

#### POST /tasks
Register a new task.

```json
// Request
{
    "name": "Update behavioral decoding peaks",
    "project": "barakeet",
    "status": "computing",           // optional, defaults to "pending"
    "source": "claude-code",         // optional
    "depends_on": ["barakeet-behav-01"],  // optional
    "tmux_session": "update behav summary",  // optional
    "description": "Restrict behavioral decoding peaks to narrow range after word onset"
}

// Response
{
    "id": "barakeet-behav-02",       // auto-generated: {project}-{short_name}-{counter}
    "status": "computing",
    "created_at": "2026-03-18T15:25:00Z"
}
```

#### PATCH /tasks/{id}
Update task fields. This is the primary way to change status.

```json
// Request
{
    "status": "waiting-on-me",
    "description": "Plots ready for review in notebooks/ganong_inspect.ipynb"
}

// Response: updated task object
```

**Notification trigger:** Any status transition TO `waiting-on-me` sends an ntfy push.

#### POST /tasks/{id}/log
Append a log entry (stdout capture, notes, whatever).

```json
{
    "content": "Completed 8/10 subjects. Subject S07 had convergence issues.",
    "source": "snakemake"
}
```

#### POST /tasks/{id}/artifacts
Attach an artifact (plot, result file, summary).

```json
{
    "artifact_type": "plot",
    "path": "/data/barakeet/figures/ganong_population.png",
    "description": "Population-level Ganong effect across 137 electrodes"
}
```
Or for inline content:
```json
{
    "artifact_type": "text",
    "content": "Key finding: 6/10 subjects show significant neural Ganong effect (p < 0.01). Effect size correlates with behavioral effect (r=0.73).",
    "description": "Summary of ganong neural results"
}
```

#### POST /reports
Generate a batch report from selected tasks.

```json
// Request
{
    "task_ids": ["barakeet-ganong-01", "barakeet-acoustic-03", "barakeet-behav-02"],
    // OR
    "project": "barakeet",          // all tasks in project
    "statuses": ["waiting-on-me", "done"],  // filter by status
    "since": "2026-03-18T14:00:00Z",  // only tasks updated since this time
    "format": "html"                 // "html" or "markdown"
}

// Response
{
    "report_url": "http://localhost:8450/reports/2026-03-18-barakeet.html",
    "report_path": "~/.labctl/reports/2026-03-18-barakeet.html",
    "task_count": 3,
    "markdown": "..."               // also return raw markdown
}
```

The generated report should contain, for each task:
1. Task name, status, duration
2. Timeline of events (status changes, key log entries)
3. Embedded artifacts: plots shown inline (as `<img>` with `file://` paths or base64), text summaries shown as blockquotes, tables rendered as HTML
4. A section at the bottom: "Decisions needed" — listing tasks in `waiting-on-me` with their latest notes

#### GET /tasks
List tasks with filters.

```
GET /tasks?project=barakeet&status=computing,waiting-on-me&since=2026-03-18T14:00:00
```

#### GET /dashboard
Serve a single-page HTML dashboard. Details in dashboard section below.

### CLI: `labctl`

The CLI is a thin wrapper around the API. It talks to `localhost:8450`.

```bash
# Register a task
labctl add "Update behav decoding peaks" --project barakeet --status computing --tmux "update behav summary"

# Update status
labctl status barakeet-behav-02 waiting-on-me

# Quick done
labctl done barakeet-behav-02

# Append a log note
labctl log barakeet-behav-02 "Completed 8/10 subjects, S07 had issues"

# Attach a plot
labctl artifact barakeet-behav-02 plot /data/barakeet/figures/ganong_population.png

# Attach a text summary
labctl artifact barakeet-behav-02 text "6/10 subjects show significant effect"

# List active tasks
labctl ls                           # all non-done tasks
labctl ls --project barakeet        # filter by project
labctl ls --status waiting-on-me    # what needs my attention?

# Generate a batch report
labctl report --project barakeet --status waiting-on-me,done --open
# --open flag: opens the HTML report in the default browser

# Wrap a command: auto-register, auto-update status on completion
labctl run --name "Ganong summary" --project barakeet --tmux "ganong summary" -- python ganong_summary.py
# This registers the task as "computing", runs the command, updates to "done" or "failed" on exit,
# and sends an ntfy notification if it fails.

# View task detail
labctl show barakeet-behav-02       # show task info + recent events

# Interop: dump task list as JSON (for piping to other tools / Claude Code)
labctl ls --json
```

### Snakemake integration

Provide a small Python module that can be imported in Snakefiles:

```python
# In Snakefile
from labctl.snakemake import LabctlPlugin

labctl = LabctlPlugin(project="barakeet")

# Option 1: Auto-register all rules
# Add to top of Snakefile:
onstart:
    labctl.on_pipeline_start(workflow)

onsuccess:
    labctl.on_pipeline_success()

onerror:
    labctl.on_pipeline_error(log)

# Option 2: Per-rule tracking (for long rules)
rule acoustic_decoding:
    input: ...
    output: ...
    run:
        task = labctl.start_rule("acoustic_decoding")
        shell("python acoustic_decode.py ...")
        labctl.finish_rule(task, artifacts=[output[0]])
```

The plugin should:
- Register the pipeline run as a parent task
- Optionally register individual rules as subtasks
- Update status on completion/failure
- Capture snakemake's summary stats (rules completed, failed, etc.) as a log entry

Also provide a simpler approach — a standalone script that wraps snakemake:

```bash
labctl run --name "Full pipeline" --project barakeet -- snakemake -j4 --configfile config.yaml
```

### Notebook integration

A small helper module:

```python
# In a notebook cell
from labctl import notebook as lab

# Register this notebook session
task = lab.task("Inspect ganong population results", project="barakeet")

# ... do analysis ...

# Log a finding
task.log("6/10 subjects show significant neural Ganong effect")

# Attach current matplotlib figure
task.artifact_fig(description="Population Ganong effect")

# Attach a dataframe summary
task.artifact_table(df.describe(), description="Summary statistics")

# Mark as needing your review (sends notification)
task.needs_review("Plots ready — check correlation between behavioral and neural effects")

# Mark done
task.done()
```

`task.artifact_fig()` should save the current `plt.gcf()` to `~/.labctl/artifacts/{task_id}/{timestamp}.png` and register it.

### Claude Code integration

Claude Code interacts via curl or the Python client. Include this in instructions for Claude Code project configs (CLAUDE.md or similar):

```markdown
## Task tracking with labctl

When starting a new analysis task, register it:
```bash
curl -s -X POST http://localhost:8450/tasks \
  -H "Content-Type: application/json" \
  -d '{"name": "TASK_NAME", "project": "PROJECT", "status": "waiting-on-claude", "source": "claude-code"}'
```

When done, update status and log results:
```bash
curl -s -X PATCH http://localhost:8450/tasks/TASK_ID \
  -H "Content-Type: application/json" \
  -d '{"status": "waiting-on-me"}'

curl -s -X POST http://localhost:8450/tasks/TASK_ID/log \
  -H "Content-Type: application/json" \
  -d '{"content": "SUMMARY_OF_WHAT_WAS_DONE", "source": "claude-code"}'
```

Before starting work, check if there are tasks assigned:
```bash
curl -s http://localhost:8450/tasks?status=waiting-on-claude | python -m json.tool
```
```

Also provide a tiny Python client library so Claude Code can do:
```python
from labctl.client import LabCtl
lab = LabCtl()
task = lab.create_task("Replot ganong with adjusted probas", project="barakeet")
# ... do work ...
task.log("Adjusted decoder probabilities to ensure zero crossing. Replots saved to figures/")
task.attach("plot", "/data/barakeet/figures/ganong_adjusted.png")
task.set_status("waiting-on-me")  # triggers notification
```

### ntfy.sh notifications

Configuration in `~/.labctl/config.toml`:

```toml
[notifications]
enabled = true
ntfy_topic = "labctl-yourname"     # user picks a unique topic
ntfy_server = "https://ntfy.sh"     # or self-hosted

# What transitions trigger a notification
notify_on = ["waiting-on-me", "failed"]

# Optional: include task details in notification
include_last_log = true
```

Notification payload example:
```
Title: labctl: barakeet-ganong-01 needs review
Body: "Ganong population analysis" finished (12m 34s). 
Last log: "6/10 subjects show significant effect (p < 0.01)"
Tags: microscope
Priority: default
```

For failures:
```
Title: ⚠️ labctl: barakeet-acoustic-03 FAILED
Body: "Acoustic decoding morphology" failed after 4m 12s.
Last log: "ValueError: decoder probabilities do not sum to 1"
Tags: warning
Priority: high
```

### Web dashboard

Served at `GET /dashboard` (i.e., `http://localhost:8450/dashboard`).

Single HTML page with embedded JS that polls `GET /tasks` every 5 seconds.

Layout:
```
┌──────────────────────────────────────────────────────┐
│  labctl dashboard                     [project ▼]    │
├──────────────────────────────────────────────────────┤
│                                                      │
│  🔴 NEEDS YOUR ATTENTION (3)                         │
│  ┌────────────────────────────────────────────────┐  │
│  │ barakeet-ganong-01  "Ganong population"  12m   │  │
│  │ barakeet-behav-02   "Behav peaks"         8m   │  │
│  │ ideal-analogy-01    "Analogy barplots"    3m   │  │
│  └────────────────────────────────────────────────┘  │
│                                                      │
│  ⏳ COMPUTING (2)                                    │
│  ┌────────────────────────────────────────────────┐  │
│  │ barakeet-acoustic-03 "Neurometrics"   running  │  │
│  │ ideal-barplots-01    "ER barplots"    running  │  │
│  └────────────────────────────────────────────────┘  │
│                                                      │
│  🤖 WAITING ON CLAUDE (1)                            │
│  ┌────────────────────────────────────────────────┐  │
│  │ barakeet-morpho-02  "Adjusted morphology"      │  │
│  └────────────────────────────────────────────────┘  │
│                                                      │
│  ✅ DONE TODAY (5)                       [collapse]  │
│                                                      │
│  [Generate Report: waiting-on-me tasks] [All today]  │
│                                                      │
├──────────────────────────────────────────────────────┤
│  Timeline (last 2 hours)                             │
│  15:25 ── barakeet-ganong-01 created (computing)     │
│  15:30 ── barakeet-behav-02 created (computing)      │
│  15:37 ── barakeet-ganong-01 → waiting-on-me         │
│  15:42 ── ideal-analogy-01 created (computing)       │
│  15:45 ── barakeet-behav-02 → waiting-on-me          │
│  ...                                                 │
└──────────────────────────────────────────────────────┘
```

Key features:
- Color-coded status badges
- Click a task to expand: see description, recent log entries, artifact thumbnails
- "Generate Report" button: selects visible tasks, calls POST /reports, opens in new tab
- Checkbox selection for tasks, then "Report on selected"
- Project filter dropdown
- Auto-refresh with visual indicator when something transitions to waiting-on-me (subtle flash/highlight)
- Duration display: how long since task was created / how long in current status
- Dependency visualization: if task A depends on B, show this relationship

### Batch report HTML format

The generated report (from POST /reports) should be a self-contained HTML file that looks like a research notebook / lab report. It should be optimized for:
1. Quick scanning: status badges, expandable sections
2. Interpretation: plots displayed inline at reasonable size
3. Action: a "decisions needed" section at the top
4. Passing to Claude: a "copy as markdown" button that extracts the report content for pasting into Claude app

Structure:
```
# Batch Report: barakeet — March 18, 2026 15:00–17:30

## Decisions Needed
- **barakeet-ganong-01**: Ganong population analysis complete. 
  6/10 subjects show significant effect. Does the correlation 
  with behavioral effect warrant a new figure?
- **barakeet-behav-02**: Behavioral peaks updated. Check if 
  the restricted window changes the story.

## Task Details

### barakeet-ganong-01: Ganong population analysis
Status: waiting-on-me | Duration: 12m 34s | Source: snakemake
Timeline:
  15:25 created → computing
  15:37 computing → waiting-on-me

Log:
> Completed 8/10 subjects. S07 convergence issues, excluded.
> 6/10 subjects show significant neural Ganong effect (p < 0.01)

Artifacts:
[inline plot: ganong_population.png]
[inline plot: ganong_behav_correlation.png]

---
### barakeet-behav-02: ...
```

### Project structure

```
labctl/
├── pyproject.toml
├── README.md
├── src/
│   └── labctl/
│       ├── __init__.py
│       ├── server.py          # FastAPI app
│       ├── db.py              # SQLite operations
│       ├── models.py          # Pydantic models
│       ├── notifications.py   # ntfy.sh integration
│       ├── cli.py             # Click CLI
│       ├── client.py          # Python client library (for notebooks, Claude Code)
│       ├── snakemake.py       # Snakemake plugin/helpers
│       ├── notebook.py        # Notebook helpers
│       ├── report.py          # Batch report generation
│       └── templates/
│           ├── dashboard.html # Jinja2 template for dashboard
│           └── report.html    # Jinja2 template for batch reports
├── config.example.toml
└── tests/
    ├── test_api.py
    ├── test_cli.py
    └── test_report.py
```

### Installation & setup

```bash
# On the remote server
git clone <repo>
cd labctl
pip install -e .

# Initialize
labctl init
# Creates ~/.labctl/ directory, config.toml, SQLite DB

# Edit config
vim ~/.labctl/config.toml
# Set ntfy topic, any preferences

# Start the server (probably in a dedicated tmux tab)
labctl serve
# Starts FastAPI on localhost:8450

# Or run as a background service
labctl serve --daemon
# Writes PID to ~/.labctl/labctl.pid
```

### Configuration file

`~/.labctl/config.toml`:

```toml
[server]
host = "0.0.0.0"
port = 8450

[notifications]
enabled = true
ntfy_topic = "labctl-yourname"
ntfy_server = "https://ntfy.sh"
notify_on = ["waiting-on-me", "failed"]
include_last_log = true

[dashboard]
refresh_interval_seconds = 5
default_project = ""                 # empty = show all
timezone = "America/Los_Angeles"

[reports]
artifact_embed_mode = "base64"       # "base64" (self-contained) or "filepath" (links)
default_format = "html"

[cleanup]
archive_done_after_hours = 24        # auto-archive done tasks after 24h
```

### Key design principles

1. **Zero-friction integration**: Adding labctl to an existing workflow should be one line of code or one extra CLI argument. If it's annoying to register tasks, nobody will do it.

2. **Agent-first API**: Every operation is a REST call. Claude Code, snakemake, notebooks, and the CLI are all just API clients. No special internal interfaces.

3. **Events, not state**: The database stores an event log. Current status is derived from the latest event. This means you always have a timeline and can reconstruct what happened.

4. **Notifications are interrupts for YOU, not for Claude**: Only `waiting-on-me` and `failed` send push notifications. Everything else is visible on the dashboard but doesn't buzz your phone.

5. **Reports are the core output**: The point of this tool is to let you batch-review work rather than context-switching. The report generation should be really good — well-formatted, with plots inline, and a clear "what do I need to decide" section at the top.

6. **Lightweight and local**: SQLite, single process, no external dependencies beyond ntfy.sh. Should start in < 1 second and use negligible resources.

### Stretch goals (don't build these in v1, but keep the API compatible)

- **tmux integration**: `labctl watch-tmux` daemon that monitors tmux sessions and auto-detects when a process finishes (by watching for shell prompt return), updating the corresponding task.
- **Plot diffing**: When a task generates updated versions of a plot, show before/after in the report.
- **Dependency DAG visualization**: Render the task dependency graph as an SVG in the dashboard.
- **Claude Code auto-dispatch**: A mode where `labctl` reads tasks in `waiting-on-claude` status and automatically opens a Claude Code session with the task description. (This is the "fully autonomous junior engineer" dream.)
- **Voice notification**: Integrate with a TTS service to announce task completions over speakers.
- **Slack / Claude app integration**: Post reports directly to a Slack channel or Claude conversation.
- **Snakemake DAG import**: Parse snakemake's own DAG and auto-create task entries for each rule in the current execution.

### Testing plan

1. Unit tests for DB operations and models
2. Integration tests for API endpoints (use FastAPI TestClient)
3. CLI smoke tests (register, update, list, report)
4. Manual test: run a real snakemake pipeline with labctl integration
5. Manual test: use from a Jupyter notebook
6. Manual test: curl from a shell (simulating Claude Code)

### What to build first (suggested order)

1. Data model + DB setup (`db.py`, `models.py`)
2. Core API endpoints (`server.py`) — tasks CRUD + events
3. CLI basics (`cli.py`) — add, status, ls, show
4. ntfy notifications (`notifications.py`)
5. `labctl run` wrapper (wraps any command, auto-registers, auto-updates)
6. Dashboard HTML (`dashboard.html`, served by the API)
7. Notebook helper (`notebook.py`)
8. Snakemake integration (`snakemake.py`)
9. Batch report generation (`report.py`, `report.html`)
10. Python client library (`client.py`)
