"""Tests for batch report generation."""

from pathlib import Path

import pytest

from labctl import db, report as report_module


def _make_task(name="Test analysis", project="barakeet", status="waiting-on-me"):
    return db.create_task(name=name, project=project, status=status, source="test")


def test_report_generates_html(tmp_path, monkeypatch):
    import labctl.db as db_module
    reports_dir = tmp_path / "reports"
    reports_dir.mkdir()
    monkeypatch.setattr(db_module, "REPORTS_DIR", reports_dir)

    task = _make_task()
    result = report_module.generate_report([task], fmt="html")

    assert result["task_count"] == 1
    assert "report_url" in result
    assert result["report_path"].endswith(".html")

    html = Path(result["report_path"]).read_text()
    assert "<!DOCTYPE html>" in html
    assert task["name"] in html
    assert task["id"] in html


def test_report_decisions_needed_section(tmp_path, monkeypatch):
    import labctl.db as db_module
    reports_dir = tmp_path / "reports"
    reports_dir.mkdir()
    monkeypatch.setattr(db_module, "REPORTS_DIR", reports_dir)

    task = _make_task(status="waiting-on-me")
    result = report_module.generate_report([task], fmt="html")

    html = Path(result["report_path"]).read_text()
    assert "Decisions Needed" in html


def test_report_no_decisions_section_when_none(tmp_path, monkeypatch):
    import labctl.db as db_module
    reports_dir = tmp_path / "reports"
    reports_dir.mkdir()
    monkeypatch.setattr(db_module, "REPORTS_DIR", reports_dir)

    task = _make_task(status="done")
    result = report_module.generate_report([task], fmt="html")

    html = Path(result["report_path"]).read_text()
    assert "Decisions Needed" not in html


def test_report_markdown_format(tmp_path, monkeypatch):
    import labctl.db as db_module
    reports_dir = tmp_path / "reports"
    reports_dir.mkdir()
    monkeypatch.setattr(db_module, "REPORTS_DIR", reports_dir)

    task = _make_task()
    result = report_module.generate_report([task], fmt="markdown")

    assert result["report_path"].endswith(".md")
    md = Path(result["report_path"]).read_text()
    assert "# Batch Report" in md
    assert task["id"] in md


def test_report_markdown_in_response(tmp_path, monkeypatch):
    import labctl.db as db_module
    reports_dir = tmp_path / "reports"
    reports_dir.mkdir()
    monkeypatch.setattr(db_module, "REPORTS_DIR", reports_dir)

    task = _make_task()
    result = report_module.generate_report([task], fmt="html")
    assert "# Batch Report" in result["markdown"]
    assert task["name"] in result["markdown"]


def test_report_embeds_base64_image(tmp_path, monkeypatch):
    import labctl.db as db_module
    reports_dir = tmp_path / "reports"
    reports_dir.mkdir()
    monkeypatch.setattr(db_module, "REPORTS_DIR", reports_dir)

    # Create a fake PNG file
    fake_png = tmp_path / "test_plot.png"
    fake_png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 100)  # minimal PNG header

    task = _make_task()
    db.attach_artifact(task["id"], artifact_type="plot", path=str(fake_png), description="Test plot")

    result = report_module.generate_report([db.get_task(task["id"])], fmt="html")
    html = Path(result["report_path"]).read_text()

    assert "data:image/png;base64," in html


def test_report_multiple_tasks(tmp_path, monkeypatch):
    import labctl.db as db_module
    reports_dir = tmp_path / "reports"
    reports_dir.mkdir()
    monkeypatch.setattr(db_module, "REPORTS_DIR", reports_dir)

    tasks = [
        _make_task("Ganong analysis", status="waiting-on-me"),
        _make_task("Acoustic decoding", status="done"),
        _make_task("Behavioral peaks", status="computing"),
    ]
    result = report_module.generate_report(tasks, fmt="html")

    assert result["task_count"] == 3
    html = Path(result["report_path"]).read_text()
    for t in tasks:
        assert t["name"] in html


def test_report_includes_log_entries(tmp_path, monkeypatch):
    import labctl.db as db_module
    reports_dir = tmp_path / "reports"
    reports_dir.mkdir()
    monkeypatch.setattr(db_module, "REPORTS_DIR", reports_dir)

    task = _make_task()
    db.append_event(task["id"], "log", content="Completed 8/10 subjects. S07 had convergence issues.")

    result = report_module.generate_report([db.get_task(task["id"])], fmt="html")
    html = Path(result["report_path"]).read_text()
    assert "Completed 8/10 subjects" in html


def test_format_duration():
    from labctl.report import _format_duration
    assert _format_duration("2026-03-18T15:00:00+00:00", "2026-03-18T15:01:30+00:00") == "1m 30s"
    assert _format_duration("2026-03-18T15:00:00+00:00", "2026-03-18T15:00:45+00:00") == "45s"
    assert _format_duration("2026-03-18T13:00:00+00:00", "2026-03-18T15:15:00+00:00") == "2h 15m"
