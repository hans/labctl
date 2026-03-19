"""Pydantic request/response models for labctl."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


TaskStatus = Literal[
    "pending",
    "computing",
    "waiting-on-claude",
    "waiting-on-me",
    "blocked",
    "done",
    "failed",
]

ArtifactType = Literal["plot", "table", "text", "file"]
ReportFormat = Literal["html", "markdown"]


# ---------------------------------------------------------------------------
# Task
# ---------------------------------------------------------------------------

class TaskCreate(BaseModel):
    name: str
    project: str
    status: TaskStatus = "pending"
    source: str | None = None
    depends_on: list[str] = Field(default_factory=list)
    tmux_session: str | None = None
    description: str | None = None
    metadata: dict[str, Any] | None = None
    session_id: str | None = None
    script_path: str | None = None


class TaskUpdate(BaseModel):
    status: TaskStatus | None = None
    description: str | None = None
    depends_on: list[str] | None = None
    tmux_session: str | None = None
    metadata: dict[str, Any] | None = None
    source: str | None = None
    session_id: str | None = None
    script_path: str | None = None


class TaskResponse(BaseModel):
    id: str
    name: str
    project: str
    status: str
    status_since: str | None = None
    created_at: str
    updated_at: str
    source: str | None = None
    depends_on: list[str] = Field(default_factory=list)
    tmux_session: str | None = None
    description: str | None = None
    metadata: dict[str, Any] | None = None
    archived_at: str | None = None
    session_id: str | None = None
    script_path: str | None = None


class TaskDetail(TaskResponse):
    events: list[EventResponse] = Field(default_factory=list)
    artifacts: list[ArtifactResponse] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------

class LogEntry(BaseModel):
    content: str
    source: str | None = None


class EventResponse(BaseModel):
    id: int
    task_id: str
    timestamp: str
    event_type: str
    old_status: str | None = None
    new_status: str | None = None
    content: str | None = None
    source: str | None = None


# ---------------------------------------------------------------------------
# Artifacts
# ---------------------------------------------------------------------------

class ArtifactCreate(BaseModel):
    artifact_type: ArtifactType
    path: str | None = None
    content: str | None = None
    description: str | None = None


class ArtifactResponse(BaseModel):
    id: int
    task_id: str
    timestamp: str
    artifact_type: str
    path: str | None = None
    content: str | None = None
    description: str | None = None


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------

class ReportRequest(BaseModel):
    task_ids: list[str] | None = None
    project: str | None = None
    statuses: list[TaskStatus] | None = None
    since: str | None = None
    format: ReportFormat = "html"


class ReportResponse(BaseModel):
    report_url: str
    report_path: str
    task_count: int
    markdown: str
