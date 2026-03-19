"""Shared test fixtures."""

import os
import tempfile
from pathlib import Path

import pytest

# Redirect labctl home to a temp dir for all tests
@pytest.fixture(autouse=True)
def isolated_labctl_home(monkeypatch, tmp_path):
    """Redirect ~/.labctl to a temp directory for isolation."""
    labctl_home = tmp_path / ".labctl"
    labctl_home.mkdir()

    import labctl.db as db_module

    monkeypatch.setattr(db_module, "LABCTL_DIR", labctl_home)
    monkeypatch.setattr(db_module, "DB_PATH", labctl_home / "labctl.db")
    monkeypatch.setattr(db_module, "ARTIFACTS_DIR", labctl_home / "artifacts")
    monkeypatch.setattr(db_module, "REPORTS_DIR", labctl_home / "reports")
    monkeypatch.setattr(db_module, "SESSIONS_DIR", labctl_home / "sessions")

    db_module.init_db()
    yield labctl_home
