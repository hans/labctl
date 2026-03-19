"""Tests for report pruning and orphaned artifact detection."""

import os
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from labctl import db
from labctl.report import prune_old_reports


def _make_old_report(reports_dir: Path, name: str, age_days: int) -> Path:
    """Create a report file and backdate its mtime."""
    p = reports_dir / name
    p.write_text("<html>old report</html>")
    old_mtime = time.time() - age_days * 86400
    os.utime(p, (old_mtime, old_mtime))
    return p


# ---------------------------------------------------------------------------
# prune_old_reports
# ---------------------------------------------------------------------------

def test_prune_deletes_old_reports(isolated_labctl_home):
    import labctl.db as db_module
    reports_dir = db_module.REPORTS_DIR

    old = _make_old_report(reports_dir, "2026-01-01-1200-old.html", age_days=60)
    recent = _make_old_report(reports_dir, "2026-03-17-0900-recent.html", age_days=1)

    deleted = prune_old_reports(keep_days=30)

    assert old.name in deleted
    assert not old.exists()
    assert recent.exists()


def test_prune_keeps_recent_reports(isolated_labctl_home):
    import labctl.db as db_module
    reports_dir = db_module.REPORTS_DIR

    _make_old_report(reports_dir, "2026-03-15-0000-recent.html", age_days=3)

    deleted = prune_old_reports(keep_days=30)

    assert deleted == []
    assert len(list(reports_dir.iterdir())) == 1


def test_prune_keep_days_zero_deletes_nothing(isolated_labctl_home):
    import labctl.db as db_module
    reports_dir = db_module.REPORTS_DIR

    _make_old_report(reports_dir, "2024-01-01-0000-ancient.html", age_days=999)

    deleted = prune_old_reports(keep_days=0)

    assert deleted == []


def test_prune_handles_both_extensions(isolated_labctl_home):
    import labctl.db as db_module
    reports_dir = db_module.REPORTS_DIR

    old_html = _make_old_report(reports_dir, "old.html", age_days=60)
    old_md = _make_old_report(reports_dir, "old.md", age_days=60)

    deleted = prune_old_reports(keep_days=30)

    assert old_html.name in deleted
    assert old_md.name in deleted


# ---------------------------------------------------------------------------
# get_orphaned_artifacts
# ---------------------------------------------------------------------------

def test_get_orphaned_artifacts_missing_file(isolated_labctl_home):
    task = db.create_task(name="Ganong analysis", project="barakeet", status="computing")
    db.attach_artifact(task["id"], artifact_type="plot", path="/nonexistent/plot.png", description="missing plot")

    orphans = db.get_orphaned_artifacts()

    assert len(orphans) == 1
    assert orphans[0]["path"] == "/nonexistent/plot.png"
    assert orphans[0]["task_id"] == task["id"]


def test_get_orphaned_artifacts_existing_file(isolated_labctl_home, tmp_path):
    real_plot = tmp_path / "real_plot.png"
    real_plot.write_bytes(b"\x89PNG\r\n" + b"\x00" * 50)

    task = db.create_task(name="Real plot task", project="barakeet", status="done")
    db.attach_artifact(task["id"], artifact_type="plot", path=str(real_plot))

    orphans = db.get_orphaned_artifacts()

    assert orphans == []


def test_get_orphaned_artifacts_ignores_text_artifacts(isolated_labctl_home):
    task = db.create_task(name="Text task", project="barakeet", status="done")
    db.attach_artifact(task["id"], artifact_type="text", content="some result")
    db.attach_artifact(task["id"], artifact_type="table", content="| col |\n| val |")

    orphans = db.get_orphaned_artifacts()

    assert orphans == []


def test_get_orphaned_artifacts_mixed(isolated_labctl_home, tmp_path):
    real_plot = tmp_path / "real.png"
    real_plot.write_bytes(b"\x89PNG\r\n" + b"\x00" * 50)

    task = db.create_task(name="Mixed", project="barakeet", status="done")
    db.attach_artifact(task["id"], artifact_type="plot", path=str(real_plot))
    db.attach_artifact(task["id"], artifact_type="plot", path="/missing/plot.png", description="gone")

    orphans = db.get_orphaned_artifacts()

    assert len(orphans) == 1
    assert orphans[0]["path"] == "/missing/plot.png"


# ---------------------------------------------------------------------------
# Auto-prune in generate_report
# ---------------------------------------------------------------------------

def test_generate_report_auto_prunes(isolated_labctl_home, monkeypatch):
    import labctl.db as db_module
    import labctl.report as report_module

    reports_dir = db_module.REPORTS_DIR
    old = _make_old_report(reports_dir, "2026-01-01-0000-old.html", age_days=60)

    # Patch config to return keep_days=30
    monkeypatch.setattr(report_module, "_load_reports_config", lambda: {"keep_days": 30})

    task = db.create_task(name="Auto prune test", project="barakeet", status="done")
    report_module.generate_report([task], fmt="html")

    assert not old.exists()


def test_generate_report_no_prune_when_keep_days_zero(isolated_labctl_home, monkeypatch):
    import labctl.db as db_module
    import labctl.report as report_module

    reports_dir = db_module.REPORTS_DIR
    old = _make_old_report(reports_dir, "2026-01-01-0000-old.html", age_days=999)

    monkeypatch.setattr(report_module, "_load_reports_config", lambda: {"keep_days": 0})

    task = db.create_task(name="No prune test", project="barakeet", status="done")
    report_module.generate_report([task], fmt="html")

    assert old.exists()
