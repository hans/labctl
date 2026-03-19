"""Integration tests for the FastAPI endpoints."""

import pytest
from fastapi.testclient import TestClient

from labctl.server import app

client = TestClient(app)


def test_create_task_basic():
    resp = client.post("/tasks", json={"name": "Ganong analysis", "project": "barakeet"})
    assert resp.status_code == 201
    data = resp.json()
    assert data["id"].startswith("barakeet-")
    assert data["status"] == "pending"
    assert data["name"] == "Ganong analysis"
    assert data["project"] == "barakeet"


def test_task_id_format():
    resp = client.post("/tasks", json={"name": "Acoustic decoding morphology", "project": "barakeet", "status": "computing"})
    assert resp.status_code == 201
    task_id = resp.json()["id"]
    # Should be barakeet-acoustic-decoding-01
    assert task_id == "barakeet-acoustic-decoding-01"


def test_task_id_counter_increments():
    client.post("/tasks", json={"name": "Acoustic decoding", "project": "barakeet"})
    resp2 = client.post("/tasks", json={"name": "Acoustic decoding", "project": "barakeet"})
    task_id = resp2.json()["id"]
    assert task_id == "barakeet-acoustic-decoding-02"


def test_create_task_with_initial_status():
    resp = client.post("/tasks", json={"name": "Neural analysis", "project": "ideal", "status": "computing"})
    assert resp.status_code == 201
    assert resp.json()["status"] == "computing"


def test_get_task():
    create_resp = client.post("/tasks", json={"name": "Test task", "project": "test"})
    task_id = create_resp.json()["id"]

    resp = client.get(f"/tasks/{task_id}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == task_id
    assert "events" in data
    assert "artifacts" in data
    # Initial event: status_change to pending
    assert len(data["events"]) == 1
    assert data["events"][0]["event_type"] == "status_change"
    assert data["events"][0]["new_status"] == "pending"


def test_get_task_not_found():
    resp = client.get("/tasks/nonexistent-task-00")
    assert resp.status_code == 404


def test_list_tasks():
    client.post("/tasks", json={"name": "Task one", "project": "p1"})
    client.post("/tasks", json={"name": "Task two", "project": "p2"})

    resp = client.get("/tasks")
    assert resp.status_code == 200
    assert len(resp.json()) >= 2


def test_list_tasks_filter_project():
    client.post("/tasks", json={"name": "Task one", "project": "alpha"})
    client.post("/tasks", json={"name": "Task two", "project": "beta"})

    resp = client.get("/tasks?project=alpha")
    tasks = resp.json()
    assert all(t["project"] == "alpha" for t in tasks)


def test_list_tasks_filter_status():
    client.post("/tasks", json={"name": "Computing task", "project": "proj", "status": "computing"})
    client.post("/tasks", json={"name": "Pending task", "project": "proj", "status": "pending"})

    resp = client.get("/tasks?status=computing")
    tasks = resp.json()
    assert all(t["status"] == "computing" for t in tasks)


def test_patch_task_status():
    create_resp = client.post("/tasks", json={"name": "Update me", "project": "test", "status": "computing"})
    task_id = create_resp.json()["id"]

    resp = client.patch(f"/tasks/{task_id}", json={"status": "done"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "done"

    # Verify event was created
    detail = client.get(f"/tasks/{task_id}").json()
    status_events = [e for e in detail["events"] if e["event_type"] == "status_change"]
    assert len(status_events) == 2  # initial + update
    assert status_events[-1]["new_status"] == "done"
    assert status_events[-1]["old_status"] == "computing"


def test_patch_task_description():
    resp = client.post("/tasks", json={"name": "Desc test", "project": "test"})
    task_id = resp.json()["id"]

    resp = client.patch(f"/tasks/{task_id}", json={"description": "Updated desc"})
    assert resp.status_code == 200
    assert resp.json()["description"] == "Updated desc"


def test_patch_task_depends_on():
    t1 = client.post("/tasks", json={"name": "Parent", "project": "test"}).json()["id"]
    resp = client.post("/tasks", json={"name": "Child", "project": "test"})
    t2 = resp.json()["id"]

    resp = client.patch(f"/tasks/{t2}", json={"depends_on": [t1]})
    assert resp.status_code == 200
    assert t1 in resp.json()["depends_on"]


def test_archive_task():
    resp = client.post("/tasks", json={"name": "Archive me", "project": "test"})
    task_id = resp.json()["id"]

    del_resp = client.delete(f"/tasks/{task_id}")
    assert del_resp.status_code == 204

    # Should not appear in default listing
    tasks = client.get("/tasks").json()
    ids = [t["id"] for t in tasks]
    assert task_id not in ids

    # Should appear with include_archived=true
    tasks_all = client.get("/tasks?include_archived=true").json()
    ids_all = [t["id"] for t in tasks_all]
    assert task_id in ids_all


def test_log_task():
    resp = client.post("/tasks", json={"name": "Log test", "project": "test"})
    task_id = resp.json()["id"]

    log_resp = client.post(f"/tasks/{task_id}/log", json={"content": "Completed 8/10 subjects", "source": "snakemake"})
    assert log_resp.status_code == 201
    assert log_resp.json()["event_type"] == "log"

    detail = client.get(f"/tasks/{task_id}").json()
    log_events = [e for e in detail["events"] if e["event_type"] == "log"]
    assert len(log_events) == 1
    assert log_events[0]["content"] == "Completed 8/10 subjects"


def test_attach_artifact_file():
    resp = client.post("/tasks", json={"name": "Artifact test", "project": "test"})
    task_id = resp.json()["id"]

    art_resp = client.post(f"/tasks/{task_id}/artifacts", json={
        "artifact_type": "plot",
        "path": "/data/figures/ganong.png",
        "description": "Population Ganong effect",
    })
    assert art_resp.status_code == 201
    assert art_resp.json()["artifact_type"] == "plot"


def test_attach_artifact_text():
    resp = client.post("/tasks", json={"name": "Text artifact", "project": "test"})
    task_id = resp.json()["id"]

    art_resp = client.post(f"/tasks/{task_id}/artifacts", json={
        "artifact_type": "text",
        "content": "6/10 subjects show significant effect (p < 0.01)",
    })
    assert art_resp.status_code == 201
    assert art_resp.json()["content"] == "6/10 subjects show significant effect (p < 0.01)"


def test_attach_artifact_requires_path_or_content():
    resp = client.post("/tasks", json={"name": "Bad artifact", "project": "test"})
    task_id = resp.json()["id"]

    art_resp = client.post(f"/tasks/{task_id}/artifacts", json={"artifact_type": "plot"})
    assert art_resp.status_code == 422


def test_report_by_project(tmp_path, monkeypatch):
    import labctl.db as db_module
    reports_dir = tmp_path / "reports2"
    reports_dir.mkdir()
    monkeypatch.setattr(db_module, "REPORTS_DIR", reports_dir)

    client.post("/tasks", json={"name": "Ganong results", "project": "barakeet", "status": "waiting-on-me"})
    client.post("/tasks", json={"name": "Acoustic results", "project": "barakeet", "status": "done"})

    resp = client.post("/reports", json={"project": "barakeet", "format": "html"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["task_count"] == 2
    assert data["report_url"].startswith("http://")
    assert len(data["markdown"]) > 0


def test_report_no_tasks():
    resp = client.post("/reports", json={"project": "nonexistent-project-xyz"})
    assert resp.status_code == 422


def test_notification_triggered_on_waiting_on_me(monkeypatch):
    sent = []

    def mock_send(task, new_status):
        sent.append((task["id"], new_status))
        return True

    import labctl.server as server_module
    monkeypatch.setattr(server_module.notifications, "send_notification", mock_send)

    resp = client.post("/tasks", json={"name": "Notify test", "project": "test", "status": "computing"})
    task_id = resp.json()["id"]

    client.patch(f"/tasks/{task_id}", json={"status": "waiting-on-me"})
    assert any(task_id == tid and ns == "waiting-on-me" for tid, ns in sent)


def test_notification_not_sent_for_computing(monkeypatch):
    """The notification MODULE filters which statuses trigger a push.
    The server always calls send_notification; the module checks notify_on config.
    Verify the real notification function does NOT send for 'computing'."""
    from labctl.notifications import send_notification

    # No config file → enabled defaults to False → no notification sent
    task = {"id": "t-01", "name": "test", "created_at": "2026-03-18T15:00:00+00:00"}
    result = send_notification(task, "computing")
    assert result is False


# ---------------------------------------------------------------------------
# session_id / script_path fields
# ---------------------------------------------------------------------------

def test_create_task_with_session_id():
    resp = client.post("/tasks", json={
        "name": "Session task",
        "project": "test",
        "session_id": "abc-123-session",
    })
    assert resp.status_code == 201
    data = resp.json()
    assert data["session_id"] == "abc-123-session"
    assert data["script_path"] is None


def test_create_task_with_script_path_remote():
    resp = client.post("/tasks", json={
        "name": "Remote script task",
        "project": "test",
        "script_path": "myserver:/home/jon/analyses/iris.ipynb",
    })
    assert resp.status_code == 201
    assert resp.json()["script_path"] == "myserver:/home/jon/analyses/iris.ipynb"


def test_create_task_with_script_path_local():
    resp = client.post("/tasks", json={
        "name": "Local script task",
        "project": "test",
        "script_path": "/home/jon/analyses/iris.py",
    })
    assert resp.status_code == 201
    assert resp.json()["script_path"] == "/home/jon/analyses/iris.py"


def test_patch_task_sets_script_path():
    resp = client.post("/tasks", json={"name": "Patch script", "project": "test"})
    task_id = resp.json()["id"]

    patch_resp = client.patch(f"/tasks/{task_id}", json={"script_path": "host:/path/to/script.py"})
    assert patch_resp.status_code == 200
    assert patch_resp.json()["script_path"] == "host:/path/to/script.py"


def test_patch_task_sets_session_id():
    resp = client.post("/tasks", json={"name": "Patch session", "project": "test"})
    task_id = resp.json()["id"]

    patch_resp = client.patch(f"/tasks/{task_id}", json={"session_id": "sess-xyz"})
    assert patch_resp.status_code == 200
    assert patch_resp.json()["session_id"] == "sess-xyz"


def test_session_id_and_script_path_returned_in_list():
    client.post("/tasks", json={
        "name": "Listed task",
        "project": "listtest",
        "session_id": "list-sess",
        "script_path": "srv:/path/script.py",
    })
    tasks = client.get("/tasks?project=listtest").json()
    assert len(tasks) == 1
    assert tasks[0]["session_id"] == "list-sess"
    assert tasks[0]["script_path"] == "srv:/path/script.py"


def test_session_id_and_script_path_returned_in_detail():
    resp = client.post("/tasks", json={
        "name": "Detail task",
        "project": "detailtest",
        "session_id": "detail-sess",
        "script_path": "host:/detail/script.py",
    })
    task_id = resp.json()["id"]

    detail = client.get(f"/tasks/{task_id}").json()
    assert detail["session_id"] == "detail-sess"
    assert detail["script_path"] == "host:/detail/script.py"


def test_db_migration_is_idempotent():
    """Running _migrate_db twice should not raise."""
    from labctl import db as db_module
    conn = db_module.get_db()
    db_module._migrate_db(conn)  # first call already ran in init_db
    db_module._migrate_db(conn)  # second call should be a no-op
    conn.close()
