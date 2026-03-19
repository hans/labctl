"""SQLite database operations for labctl."""

import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

LABCTL_DIR = Path.home() / ".labctl"
DB_PATH = LABCTL_DIR / "labctl.db"
ARTIFACTS_DIR = LABCTL_DIR / "artifacts"
REPORTS_DIR = LABCTL_DIR / "reports"
SESSIONS_DIR = LABCTL_DIR / "sessions"

VALID_STATUSES = {
    "pending",
    "computing",
    "waiting-on-claude",
    "waiting-on-me",
    "blocked",
    "done",
    "failed",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    project TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    source TEXT,
    depends_on TEXT,        -- JSON array of task IDs
    tmux_session TEXT,
    description TEXT,
    metadata TEXT,          -- JSON blob
    archived_at TEXT,       -- NULL = active; ISO 8601 = archived
    session_id TEXT,        -- Claude Code session ID
    script_path TEXT        -- [HOST:]ABSOLUTE_PATH of responsible script/notebook
);

CREATE TABLE IF NOT EXISTS task_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL REFERENCES tasks(id),
    timestamp TEXT NOT NULL,
    event_type TEXT NOT NULL,   -- status_change | log | artifact | note
    old_status TEXT,
    new_status TEXT,
    content TEXT,
    source TEXT
);

CREATE INDEX IF NOT EXISTS idx_task_events_task_id ON task_events(task_id);
CREATE INDEX IF NOT EXISTS idx_task_events_type ON task_events(event_type, task_id);

CREATE TABLE IF NOT EXISTS artifacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL REFERENCES tasks(id),
    timestamp TEXT NOT NULL,
    artifact_type TEXT NOT NULL,    -- plot | table | text | file
    path TEXT,
    content TEXT,
    description TEXT
);

CREATE INDEX IF NOT EXISTS idx_artifacts_task_id ON artifacts(task_id);
"""

# View is created separately (needs DROP and recreate to update)
STATUS_VIEW = """
CREATE VIEW IF NOT EXISTS current_task_status AS
SELECT te.task_id,
       te.new_status AS status,
       te.timestamp  AS status_since
FROM task_events te
WHERE te.event_type = 'status_change'
  AND te.id = (
      SELECT MAX(id) FROM task_events
      WHERE task_id = te.task_id AND event_type = 'status_change'
  );
"""


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def _migrate_db(conn: sqlite3.Connection) -> None:
    """Add new columns to existing DBs (idempotent)."""
    existing = {row[1] for row in conn.execute("PRAGMA table_info(tasks)")}
    migrations = []
    if "session_id" not in existing:
        migrations.append("ALTER TABLE tasks ADD COLUMN session_id TEXT")
    if "script_path" not in existing:
        migrations.append("ALTER TABLE tasks ADD COLUMN script_path TEXT")
    for stmt in migrations:
        conn.execute(stmt)
    if migrations:
        conn.commit()


def init_db() -> None:
    LABCTL_DIR.mkdir(exist_ok=True)
    ARTIFACTS_DIR.mkdir(exist_ok=True)
    REPORTS_DIR.mkdir(exist_ok=True)
    SESSIONS_DIR.mkdir(exist_ok=True)

    conn = get_db()
    with conn:
        conn.executescript(SCHEMA)
        conn.executescript(STATUS_VIEW)
    _migrate_db(conn)
    conn.close()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# Task ID generation
# ---------------------------------------------------------------------------

_STOP_WORDS = {
    "a", "an", "the", "and", "or", "of", "in", "on", "at", "to", "for",
    "with", "by", "from", "up", "as", "is", "it", "its", "be", "do",
    "run", "update", "get", "set", "fix", "add", "use", "make", "check",
    "build", "test", "create", "remove", "delete",
}


def _slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _task_slug(name: str) -> str:
    """Return a slug from the first two meaningful words of name."""
    words = re.split(r"\s+", name.strip())
    meaningful = [w for w in words if w.lower() not in _STOP_WORDS and re.search(r"[a-z0-9]", w, re.I)]
    chosen = meaningful[:2] if meaningful else words[:2]
    return "-".join(_slugify(w) for w in chosen if w)


def _next_counter(conn: sqlite3.Connection, prefix: str) -> int:
    pattern = f"{prefix}-%"
    row = conn.execute(
        "SELECT MAX(CAST(SUBSTR(id, LENGTH(?) + 2) AS INTEGER)) FROM tasks WHERE id LIKE ?",
        (prefix, pattern),
    ).fetchone()
    current = row[0] if row and row[0] is not None else 0
    return current + 1


def generate_task_id(conn: sqlite3.Connection, project: str, name: str) -> str:
    slug = _task_slug(name)
    prefix = f"{_slugify(project)}-{slug}"
    counter = _next_counter(conn, prefix)
    return f"{prefix}-{counter:02d}"


# ---------------------------------------------------------------------------
# Task CRUD
# ---------------------------------------------------------------------------

def create_task(
    *,
    name: str,
    project: str,
    status: str = "pending",
    source: str | None = None,
    depends_on: list[str] | None = None,
    tmux_session: str | None = None,
    description: str | None = None,
    metadata: dict | None = None,
    session_id: str | None = None,
    script_path: str | None = None,
) -> dict:
    if status not in VALID_STATUSES:
        raise ValueError(f"Invalid status: {status}")

    conn = get_db()
    ts = now_iso()
    task_id = generate_task_id(conn, project, name)

    with conn:
        conn.execute(
            """INSERT INTO tasks (id, name, project, created_at, updated_at, source,
               depends_on, tmux_session, description, metadata, session_id, script_path)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                task_id, name, project, ts, ts, source,
                json.dumps(depends_on or []),
                tmux_session, description,
                json.dumps(metadata) if metadata else None,
                session_id, script_path,
            ),
        )
        conn.execute(
            """INSERT INTO task_events (task_id, timestamp, event_type, old_status, new_status, source)
               VALUES (?, ?, 'status_change', NULL, ?, ?)""",
            (task_id, ts, status, source or "cli"),
        )
    conn.close()
    return get_task(task_id)


def get_task(task_id: str) -> dict | None:
    conn = get_db()
    row = conn.execute(
        """SELECT t.*, s.status, s.status_since
           FROM tasks t
           LEFT JOIN current_task_status s ON t.id = s.task_id
           WHERE t.id = ?""",
        (task_id,),
    ).fetchone()
    conn.close()
    if row is None:
        return None
    return _row_to_task(row)


def list_tasks(
    *,
    project: str | None = None,
    status: list[str] | None = None,
    since: str | None = None,
    include_archived: bool = False,
) -> list[dict]:
    conn = get_db()
    query = """
        SELECT t.*, s.status, s.status_since
        FROM tasks t
        LEFT JOIN current_task_status s ON t.id = s.task_id
        WHERE 1=1
    """
    params: list = []

    if not include_archived:
        query += " AND t.archived_at IS NULL"
    if project:
        query += " AND t.project = ?"
        params.append(project)
    if status:
        placeholders = ",".join("?" * len(status))
        query += f" AND s.status IN ({placeholders})"
        params.extend(status)
    if since:
        query += " AND t.updated_at >= ?"
        params.append(since)

    query += " ORDER BY t.created_at DESC"
    rows = conn.execute(query, params).fetchall()
    conn.close()
    return [_row_to_task(r) for r in rows]


def update_task(
    task_id: str,
    *,
    status: str | None = None,
    description: str | None = None,
    depends_on: list[str] | None = None,
    tmux_session: str | None = None,
    metadata: dict | None = None,
    source: str | None = None,
    session_id: str | None = None,
    script_path: str | None = None,
) -> dict | None:
    task = get_task(task_id)
    if task is None:
        return None

    conn = get_db()
    ts = now_iso()
    fields: list[str] = ["updated_at = ?"]
    values: list = [ts]

    if description is not None:
        fields.append("description = ?")
        values.append(description)
    if depends_on is not None:
        fields.append("depends_on = ?")
        values.append(json.dumps(depends_on))
    if tmux_session is not None:
        fields.append("tmux_session = ?")
        values.append(tmux_session)
    if metadata is not None:
        fields.append("metadata = ?")
        values.append(json.dumps(metadata))
    if session_id is not None:
        fields.append("session_id = ?")
        values.append(session_id)
    if script_path is not None:
        fields.append("script_path = ?")
        values.append(script_path)

    with conn:
        conn.execute(
            f"UPDATE tasks SET {', '.join(fields)} WHERE id = ?",
            [*values, task_id],
        )

        if status is not None and status != task.get("status"):
            if status not in VALID_STATUSES:
                raise ValueError(f"Invalid status: {status}")
            conn.execute(
                """INSERT INTO task_events (task_id, timestamp, event_type, old_status, new_status, source)
                   VALUES (?, ?, 'status_change', ?, ?, ?)""",
                (task_id, ts, task.get("status"), status, source or "cli"),
            )

    conn.close()
    return get_task(task_id)


def archive_task(task_id: str) -> bool:
    conn = get_db()
    ts = now_iso()
    with conn:
        cur = conn.execute(
            "UPDATE tasks SET archived_at = ? WHERE id = ? AND archived_at IS NULL",
            (ts, task_id),
        )
    conn.close()
    return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------

def append_event(
    task_id: str,
    event_type: str,
    *,
    content: str | None = None,
    source: str | None = None,
) -> dict:
    conn = get_db()
    ts = now_iso()
    with conn:
        cur = conn.execute(
            """INSERT INTO task_events (task_id, timestamp, event_type, content, source)
               VALUES (?, ?, ?, ?, ?)""",
            (task_id, ts, event_type, content, source),
        )
        event_id = cur.lastrowid
        conn.execute("UPDATE tasks SET updated_at = ? WHERE id = ?", (ts, task_id))
    conn.close()
    return {"id": event_id, "task_id": task_id, "timestamp": ts, "event_type": event_type, "content": content, "source": source}


def get_events(task_id: str) -> list[dict]:
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM task_events WHERE task_id = ? ORDER BY id ASC",
        (task_id,),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Artifacts
# ---------------------------------------------------------------------------

def attach_artifact(
    task_id: str,
    *,
    artifact_type: str,
    path: str | None = None,
    content: str | None = None,
    description: str | None = None,
) -> dict:
    conn = get_db()
    ts = now_iso()
    with conn:
        cur = conn.execute(
            """INSERT INTO artifacts (task_id, timestamp, artifact_type, path, content, description)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (task_id, ts, artifact_type, path, content, description),
        )
        artifact_id = cur.lastrowid
        conn.execute("UPDATE tasks SET updated_at = ? WHERE id = ?", (ts, task_id))
        # also log an artifact event
        conn.execute(
            """INSERT INTO task_events (task_id, timestamp, event_type, content, source)
               VALUES (?, ?, 'artifact', ?, 'api')""",
            (task_id, ts, description or artifact_type),
        )
    conn.close()
    return {"id": artifact_id, "task_id": task_id, "timestamp": ts, "artifact_type": artifact_type,
            "path": path, "content": content, "description": description}


def get_artifacts(task_id: str) -> list[dict]:
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM artifacts WHERE task_id = ? ORDER BY id ASC",
        (task_id,),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_orphaned_artifacts() -> list[dict]:
    """Return file/plot artifacts whose path no longer exists on disk."""
    conn = get_db()
    rows = conn.execute(
        "SELECT id, task_id, path, description FROM artifacts"
        " WHERE artifact_type IN ('plot', 'file') AND path IS NOT NULL"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows if not Path(r["path"]).exists()]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _row_to_task(row: sqlite3.Row) -> dict:
    d = dict(row)
    if d.get("depends_on"):
        try:
            d["depends_on"] = json.loads(d["depends_on"])
        except (json.JSONDecodeError, TypeError):
            d["depends_on"] = []
    else:
        d["depends_on"] = []
    if d.get("metadata"):
        try:
            d["metadata"] = json.loads(d["metadata"])
        except (json.JSONDecodeError, TypeError):
            pass
    # Ensure status is present (tasks with no events get None → default "pending")
    if d.get("status") is None:
        d["status"] = "pending"
    return d
