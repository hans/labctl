"""CLI smoke tests."""

import json
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

from labctl.cli import cli


def make_task(id="test-task-name-01", name="task name", project="test", status="computing"):
    return {
        "id": id, "name": name, "project": project, "status": status,
        "created_at": "2026-03-18T15:00:00+00:00",
        "updated_at": "2026-03-18T15:01:00+00:00",
        "status_since": "2026-03-18T15:00:00+00:00",
        "source": "cli", "depends_on": [], "tmux_session": None,
        "description": None, "metadata": None, "archived_at": None,
    }


@pytest.fixture
def runner():
    return CliRunner()


def mock_response(data, status_code=200):
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = data
    resp.raise_for_status.return_value = None
    return resp


def test_add_command(runner):
    task = make_task()
    with patch("labctl.cli.requests.post", return_value=mock_response(task, 201)) as mock_post:
        result = runner.invoke(cli, ["add", "task name", "--project", "test", "--status", "computing"])
        assert result.exit_code == 0
        assert "test-task-name-01" in result.output
        call_body = mock_post.call_args.kwargs.get("json") or mock_post.call_args[1]["json"]
        assert call_body["name"] == "task name"
        assert call_body["project"] == "test"


def test_set_status_command(runner):
    updated = make_task(status="waiting-on-me")
    with patch("labctl.cli.requests.patch", return_value=mock_response(updated)):
        result = runner.invoke(cli, ["status", "test-task-name-01", "waiting-on-me"])
        assert result.exit_code == 0
        assert "waiting-on-me" in result.output


def test_done_command(runner):
    updated = make_task(status="done")
    with patch("labctl.cli.requests.patch", return_value=mock_response(updated)):
        result = runner.invoke(cli, ["done", "test-task-name-01"])
        assert result.exit_code == 0
        assert "done" in result.output.lower()


def test_log_command(runner):
    event = {"id": 1, "task_id": "test-task-name-01", "timestamp": "2026-03-18T15:05:00+00:00",
              "event_type": "log", "content": "8/10 done", "source": "cli", "old_status": None, "new_status": None}
    with patch("labctl.cli.requests.post", return_value=mock_response(event, 201)):
        result = runner.invoke(cli, ["log", "test-task-name-01", "8/10 done"])
        assert result.exit_code == 0
        assert "Logged" in result.output


def test_ls_command(runner):
    tasks = [make_task(), make_task(id="test-other-01", name="other task")]
    with patch("labctl.cli.requests.get", return_value=mock_response(tasks)):
        result = runner.invoke(cli, ["ls"])
        assert result.exit_code == 0
        assert "test-task-name-01" in result.output
        assert "test-other-01" in result.output


def test_ls_json_flag(runner):
    tasks = [make_task()]
    with patch("labctl.cli.requests.get", return_value=mock_response(tasks)):
        result = runner.invoke(cli, ["ls", "--json"])
        assert result.exit_code == 0
        parsed = json.loads(result.output)
        assert isinstance(parsed, list)
        assert parsed[0]["id"] == "test-task-name-01"


def test_ls_project_filter(runner):
    tasks = [make_task()]
    with patch("labctl.cli.requests.get", return_value=mock_response(tasks)) as mock_get:
        result = runner.invoke(cli, ["ls", "--project", "test"])
        assert result.exit_code == 0
        call_params = mock_get.call_args.kwargs.get("params", {})
        assert call_params.get("project") == "test"


def test_ls_empty(runner):
    with patch("labctl.cli.requests.get", return_value=mock_response([])):
        result = runner.invoke(cli, ["ls"])
        assert result.exit_code == 0
        assert "No tasks" in result.output


def test_show_command(runner):
    detail = {**make_task(), "events": [], "artifacts": []}
    with patch("labctl.cli.requests.get", return_value=mock_response(detail)):
        result = runner.invoke(cli, ["show", "test-task-name-01"])
        assert result.exit_code == 0
        assert "test-task-name-01" in result.output
        assert "task name" in result.output


def test_report_command(runner):
    report_data = {
        "report_url": "http://localhost:8450/reports/report.html",
        "report_path": "/tmp/report.html",
        "task_count": 2,
        "markdown": "# Report",
    }
    with patch("labctl.cli.requests.post", return_value=mock_response(report_data)):
        result = runner.invoke(cli, ["report", "--project", "test"])
        assert result.exit_code == 0
        assert "report.html" in result.output


def test_run_command_success(runner):
    created_task = make_task(status="computing")
    done_task = make_task(status="done")
    log_event = {"id": 2, "task_id": "test-task-name-01", "timestamp": "2026-03-18T15:06:00+00:00",
                 "event_type": "log", "content": "done", "source": "cli", "old_status": None, "new_status": None}

    post_responses = [
        mock_response(created_task, 201),   # POST /tasks
        mock_response(log_event, 201),       # POST /tasks/.../log
    ]
    patch_responses = [mock_response(done_task)]  # PATCH /tasks/...

    with patch("labctl.cli.requests.post", side_effect=post_responses), \
         patch("labctl.cli.requests.patch", side_effect=patch_responses):
        result = runner.invoke(cli, ["run", "--name", "Test cmd", "--project", "test", "--", "python", "-c", "print('ok')"])
        assert result.exit_code == 0
        assert "Done" in result.output


def test_run_command_failure(runner):
    created_task = make_task(status="computing")
    failed_task = make_task(status="failed")
    log_event = {"id": 2, "task_id": "test-task-name-01", "timestamp": "2026-03-18T15:06:00+00:00",
                 "event_type": "log", "content": "failed", "source": "cli", "old_status": None, "new_status": None}

    with patch("labctl.cli.requests.post", side_effect=[mock_response(created_task, 201), mock_response(log_event, 201)]), \
         patch("labctl.cli.requests.patch", return_value=mock_response(failed_task)):
        result = runner.invoke(cli, ["run", "--name", "Fail cmd", "--project", "test", "--", "python", "-c", "import sys; sys.exit(1)"])
        assert result.exit_code == 1
        assert "Failed" in result.output


# ---------------------------------------------------------------------------
# session_id / script_path / open command
# ---------------------------------------------------------------------------

def test_add_script_option(runner):
    task = make_task()
    with patch("labctl.cli.requests.post", return_value=mock_response(task, 201)) as mock_post:
        result = runner.invoke(cli, [
            "add", "task name", "--project", "test",
            "--script", "myserver:/home/jon/analyses/iris.py",
        ])
        assert result.exit_code == 0
        body = mock_post.call_args.kwargs.get("json") or mock_post.call_args[1]["json"]
        assert body["script_path"] == "myserver:/home/jon/analyses/iris.py"


def test_add_without_script_sends_no_script_path(runner):
    task = make_task()
    with patch("labctl.cli.requests.post", return_value=mock_response(task, 201)) as mock_post:
        result = runner.invoke(cli, ["add", "task name", "--project", "test"])
        assert result.exit_code == 0
        body = mock_post.call_args.kwargs.get("json") or mock_post.call_args[1]["json"]
        assert "script_path" not in body


def test_show_displays_session_and_script(runner):
    detail = {
        **make_task(),
        "session_id": "sess-abc",
        "script_path": "host:/path/script.py",
        "events": [],
        "artifacts": [],
    }
    with patch("labctl.cli.requests.get", return_value=mock_response(detail)):
        result = runner.invoke(cli, ["show", "test-task-name-01"])
        assert result.exit_code == 0
        assert "sess-abc" in result.output
        assert "host:/path/script.py" in result.output
        assert "vscode://vscode-remote/ssh-remote+host/path/script.py" in result.output


def test_run_autodetects_python_script(runner, tmp_path):
    script = tmp_path / "analyze.py"
    script.write_text("print('hello')")

    created_task = make_task(status="computing")
    done_task = make_task(status="done")
    log_event = {"id": 2, "task_id": "test-task-name-01", "timestamp": "2026-03-18T15:06:00+00:00",
                 "event_type": "log", "content": "done", "source": "cli", "old_status": None, "new_status": None}

    with patch("labctl.cli.requests.post", side_effect=[mock_response(created_task, 201), mock_response(log_event, 201)]) as mock_post, \
         patch("labctl.cli.requests.patch", return_value=mock_response(done_task)):
        result = runner.invoke(cli, [
            "run", "--name", "Analyze", "--project", "test", "--", "python", str(script),
        ])
        assert result.exit_code == 0
        create_body = mock_post.call_args_list[0].kwargs.get("json") or mock_post.call_args_list[0][1]["json"]
        assert create_body.get("script_path") == str(script.resolve())


def test_run_no_script_arg_sends_no_script_path(runner):
    created_task = make_task(status="computing")
    done_task = make_task(status="done")
    log_event = {"id": 2, "task_id": "test-task-name-01", "timestamp": "2026-03-18T15:06:00+00:00",
                 "event_type": "log", "content": "done", "source": "cli", "old_status": None, "new_status": None}

    with patch("labctl.cli.requests.post", side_effect=[mock_response(created_task, 201), mock_response(log_event, 201)]) as mock_post, \
         patch("labctl.cli.requests.patch", return_value=mock_response(done_task)):
        result = runner.invoke(cli, [
            "run", "--name", "Echo cmd", "--project", "test", "--", "echo", "hello",
        ])
        assert result.exit_code == 0
        create_body = mock_post.call_args_list[0].kwargs.get("json") or mock_post.call_args_list[0][1]["json"]
        assert "script_path" not in create_body


def test_open_command_remote_uri(runner):
    task = {**make_task(), "script_path": "myserver:/home/jon/iris.py", "events": [], "artifacts": []}
    with patch("labctl.cli.requests.get", return_value=mock_response(task)), \
         patch("labctl.cli.click.launch") as mock_launch:
        result = runner.invoke(cli, ["open", "test-task-name-01"])
        assert result.exit_code == 0
        expected_uri = "vscode://vscode-remote/ssh-remote+myserver/home/jon/iris.py"
        assert expected_uri in result.output
        mock_launch.assert_called_once_with(expected_uri)


def test_open_command_local_uri(runner):
    task = {**make_task(), "script_path": "/home/jon/iris.py", "events": [], "artifacts": []}
    with patch("labctl.cli.requests.get", return_value=mock_response(task)), \
         patch("labctl.cli.click.launch"):
        result = runner.invoke(cli, ["open", "test-task-name-01"])
        assert result.exit_code == 0
        assert "vscode://file/home/jon/iris.py" in result.output


def test_open_command_no_script_exits(runner):
    task = {**make_task(), "script_path": None, "events": [], "artifacts": []}
    with patch("labctl.cli.requests.get", return_value=mock_response(task)):
        result = runner.invoke(cli, ["open", "test-task-name-01"])
        assert result.exit_code == 1


def test_vscode_uri_remote():
    from labctl.cli import _vscode_uri
    uri = _vscode_uri("myserver:/home/jon/analyses/iris.ipynb")
    assert uri == "vscode://vscode-remote/ssh-remote+myserver/home/jon/analyses/iris.ipynb"


def test_vscode_uri_local():
    from labctl.cli import _vscode_uri
    uri = _vscode_uri("/home/jon/analyses/iris.py")
    assert uri == "vscode://file/home/jon/analyses/iris.py"


def test_vscode_uri_no_false_host_match():
    """A path like /home/jon/file.py should not be treated as HOST:PATH."""
    from labctl.cli import _vscode_uri
    # colon only appears after position 0; no colon → local
    uri = _vscode_uri("/tmp/script.py")
    assert uri.startswith("vscode://file")
