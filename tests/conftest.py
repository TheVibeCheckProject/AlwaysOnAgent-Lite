"""Every test runs in a throwaway settings folder, never your real one (~/.alwayson_lite).

Until 2026-11-11 the suite used the real folder: each run renamed the user to "Alex", replaced the Gemini key with a
fake one, cleared the Google settings and left a test open loop in the real memory. core.config reads ALWAYSON_HOME
when it's first imported, and pytest loads this file before any test module imports it.
"""
import atexit
import os
import shutil
import tempfile
from pathlib import Path

_HOME = tempfile.mkdtemp(prefix="alwayson-lite-tests-")
os.environ["ALWAYSON_HOME"] = _HOME
atexit.register(shutil.rmtree, _HOME, True)


import pytest


@pytest.fixture(autouse=True)
def _fresh_model_routes():
    """core.llm remembers which models hit their limit; one test's failures mustn't reorder another's models."""
    from core.llm import ROUTES
    ROUTES.reset()
    yield
    ROUTES.reset()


def pytest_sessionstart(session):
    from core.config import CONFIG_DIR

    real = Path.home() / ".alwayson_lite"
    assert CONFIG_DIR.resolve() != real.resolve(), "tests must never use the real settings folder"
