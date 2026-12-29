"""Tests for AlwaysOnAgent Lite packaging, entry points, and public neutrality."""
import re
import tomllib
from pathlib import Path
from server.app import resolve_static_dir

BASE_DIR = Path(__file__).resolve().parent.parent


def test_static_directory_resolution():
    """Ensure static directory is properly found and contains index.html."""
    sdir = resolve_static_dir()
    assert sdir.exists()
    assert (sdir / "index.html").exists()
    assert (sdir / "css" / "style.css").exists()
    assert (sdir / "js" / "app.js").exists()


def test_pyproject_toml_structure():
    """Ensure pyproject.toml defines correct metadata, scripts, and dependencies."""
    pyproject_file = BASE_DIR / "pyproject.toml"
    assert pyproject_file.exists()

    with open(pyproject_file, "rb") as f:
        data = tomllib.load(f)

    project = data.get("project", {})
    assert project.get("name") == "alwaysonagent-lite"
    assert "version" in project.get("dynamic", [])
    assert data["tool"]["setuptools"]["dynamic"]["version"] == {"attr": "core.version.__version__"}
    assert project.get("requires-python") == ">=3.10"

    scripts = project.get("scripts", {})
    assert scripts.get("alwaysonagent-lite") == "run:main"
    assert scripts.get("alwayson-lite") == "run:main"

    deps = project.get("dependencies", [])
    assert any("fastapi" in d for d in deps)
    assert any("pywebview" in d for d in deps)
    assert any("uvicorn" in d for d in deps)


def test_index_html_has_neutral_onboarding_and_splash():
    """Ensure index.html contains the splash screen and no personal defaults."""
    index_html = (BASE_DIR / "static" / "index.html").read_text(encoding="utf-8")

    # Splash screen presence
    assert 'id="app-splash"' in index_html
    assert "thevibecheckproject.com" in index_html

    # No hardcoded personal name defaults in onboarding
    name_box = re.search(r'<input[^>]*id="[^"]*name[^"]*"[^>]*>', index_html)
    assert name_box is None or 'value=' not in name_box.group()
    # Setup is the step-by-step walkthrough in setup.js, which asks for their name with a neutral placeholder
    setup_js = (BASE_DIR / "static" / "js" / "setup.js").read_text(encoding="utf-8")
    assert 'id="setup-step"' in index_html
    assert 'placeholder: "Your first name"' in setup_js
