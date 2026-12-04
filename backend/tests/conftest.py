"""Shared fixtures for SmartQA's own tests.

Run from backend/:  pytest tests -q
Needs the Postgres database from .env, but NOT a Groq key: tests that touch the
LLM replace it with a scripted fake.
"""

import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # make `core` importable

from core import db, ingest  # noqa: E402

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


@pytest.fixture
def project():
    """Create a throwaway project row (and folder); delete both afterwards."""
    pid = db.create_project("pytest-project", "test", "REQ-1: test")
    ingest.project_dir(pid).mkdir(parents=True, exist_ok=True)
    yield pid
    db.delete_project(pid)
    shutil.rmtree(ingest.project_dir(pid), ignore_errors=True)


@pytest.fixture(scope="session")
def bank_root(tmp_path_factory):
    """The demo bank app unzipped, with its venv prepared once for all tests."""
    from core import executor

    pid = 990_000 + (tmp_path_factory.getbasetemp().stat().st_ino % 9_999)
    root = ingest.load_from_zip(pid, EXAMPLES / "bank_app.zip")
    ok, log = executor.prepare_env(root)
    assert ok, log
    yield root
    shutil.rmtree(root, ignore_errors=True)
