"""FastAPI server for labctl."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from labctl import db, notifications, report as report_module
from labctl.models import (
    ArtifactCreate,
    ArtifactResponse,
    EventResponse,
    LogEntry,
    ReportRequest,
    ReportResponse,
    TaskCreate,
    TaskDetail,
    TaskResponse,
    TaskUpdate,
)

app = FastAPI(title="labctl", version="0.1.0")


def _task_response(task: dict) -> TaskResponse:
    return TaskResponse(**task)


def _task_detail(task: dict) -> TaskDetail:
    events = db.get_events(task["id"])
    artifacts = db.get_artifacts(task["id"])
    return TaskDetail(
        **task,
        events=[EventResponse(**e) for e in events],
        artifacts=[ArtifactResponse(**a) for a in artifacts],
    )


def _with_last_log(task: dict) -> dict:
    """Attach last log content to task dict for notifications."""
    events = db.get_events(task["id"])
    logs = [e for e in events if e["event_type"] == "log" and e.get("content")]
    task = dict(task)
    task["last_log"] = logs[-1]["content"] if logs else None
    return task


# ---------------------------------------------------------------------------
# Tasks
# ---------------------------------------------------------------------------

@app.post("/tasks", response_model=TaskResponse, status_code=201)
def create_task(body: TaskCreate) -> TaskResponse:
    task = db.create_task(
        name=body.name,
        project=body.project,
        status=body.status,
        source=body.source,
        depends_on=body.depends_on,
        tmux_session=body.tmux_session,
        description=body.description,
        metadata=body.metadata,
        session_id=body.session_id,
        script_path=body.script_path,
    )
    return _task_response(task)


@app.get("/tasks", response_model=list[TaskResponse])
def list_tasks(
    project: str | None = Query(None),
    status: str | None = Query(None),
    since: str | None = Query(None),
    include_archived: bool = Query(False),
) -> list[TaskResponse]:
    statuses = [s.strip() for s in status.split(",")] if status else None
    tasks = db.list_tasks(
        project=project,
        status=statuses,
        since=since,
        include_archived=include_archived,
    )
    return [_task_response(t) for t in tasks]


@app.get("/tasks/{task_id}", response_model=TaskDetail)
def get_task(task_id: str) -> TaskDetail:
    task = db.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"Task {task_id!r} not found")
    return _task_detail(task)


@app.patch("/tasks/{task_id}", response_model=TaskResponse)
def update_task(task_id: str, body: TaskUpdate) -> TaskResponse:
    existing = db.get_task(task_id)
    if existing is None:
        raise HTTPException(status_code=404, detail=f"Task {task_id!r} not found")

    task = db.update_task(
        task_id,
        status=body.status,
        description=body.description,
        depends_on=body.depends_on,
        tmux_session=body.tmux_session,
        metadata=body.metadata,
        source=body.source,
        session_id=body.session_id,
        script_path=body.script_path,
    )

    if body.status and body.status != existing.get("status"):
        task_with_log = _with_last_log(task)
        notifications.send_notification(task_with_log, body.status)

    return _task_response(task)


@app.delete("/tasks/{task_id}", status_code=204)
def archive_task(task_id: str) -> None:
    if db.get_task(task_id) is None:
        raise HTTPException(status_code=404, detail=f"Task {task_id!r} not found")
    db.archive_task(task_id)


@app.post("/tasks/{task_id}/log", response_model=EventResponse, status_code=201)
def log_task(task_id: str, body: LogEntry) -> EventResponse:
    if db.get_task(task_id) is None:
        raise HTTPException(status_code=404, detail=f"Task {task_id!r} not found")
    event = db.append_event(task_id, "log", content=body.content, source=body.source)
    return EventResponse(**event)


@app.post("/tasks/{task_id}/artifacts", response_model=ArtifactResponse, status_code=201)
def attach_artifact(task_id: str, body: ArtifactCreate) -> ArtifactResponse:
    if db.get_task(task_id) is None:
        raise HTTPException(status_code=404, detail=f"Task {task_id!r} not found")
    if not body.path and not body.content:
        raise HTTPException(status_code=422, detail="Either path or content must be provided")
    artifact = db.attach_artifact(
        task_id,
        artifact_type=body.artifact_type,
        path=body.path,
        content=body.content,
        description=body.description,
    )
    return ArtifactResponse(**artifact)


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------

@app.post("/reports", response_model=ReportResponse)
def generate_report(body: ReportRequest) -> ReportResponse:
    # Resolve task list
    if body.task_ids:
        tasks = [t for tid in body.task_ids if (t := db.get_task(tid)) is not None]
    else:
        tasks = db.list_tasks(
            project=body.project,
            status=[s for s in (body.statuses or [])],
            since=body.since,
        )

    if not tasks:
        raise HTTPException(status_code=422, detail="No tasks matched the request")

    result = report_module.generate_report(tasks, fmt=body.format)
    return ReportResponse(**result)


@app.get("/reports/{filename}")
def serve_report(filename: str) -> FileResponse:
    path = db.REPORTS_DIR / filename
    if not path.exists():
        raise HTTPException(status_code=404, detail="Report not found")
    return FileResponse(path, media_type="text/html")


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------

@app.get("/dashboard", response_class=HTMLResponse)
def dashboard() -> HTMLResponse:
    template_path = Path(__file__).parent / "templates" / "dashboard.html"
    return HTMLResponse(template_path.read_text())


# ---------------------------------------------------------------------------
# Static files for artifacts
# ---------------------------------------------------------------------------

_artifacts_dir = db.ARTIFACTS_DIR
if _artifacts_dir.exists():
    app.mount("/artifacts", StaticFiles(directory=str(_artifacts_dir)), name="artifacts")
