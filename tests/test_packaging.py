"""Tests for AlwaysOnAgent Lite packaging, entry points, and public neutrality."""
import re
import tomllib
from pathlib import Path

import pytest

from server.app import resolve_static_dir

BASE_DIR = Path(__file__).resolve().parent.parent


def test_static_directory_resolution():
    """Ensure static directory is properly found and contains index.html."""
    sdir = resolve_static_dir()
    assert sdir.exists()
    assert (sdir / "index.html").exists()
    assert (sdir / "css" / "style.css").exists()
    assert (sdir / "js" / "app.js").exists()


def test_everything_the_page_uses_is_open_source():
    """The free signing for open source projects asks for it, and so does calling Lite open source. GSAP was in here until
    1.2: free to use, but not open."""
    for f in (BASE_DIR / "static").rglob("*"):
        if f.suffix in (".js", ".css", ".html"):
            text = f.read_text(encoding="utf-8")
            assert "All rights reserved" not in text and "greensock" not in text.lower(), f.name


def test_every_library_is_open_source_and_listed(tmp_path):
    from scripts import open_source_parts as parts
    found = parts.libraries()
    assert {"fastapi", "starlette", "pillow", "pywebview"} <= set(found) and "pytest" not in found
    assert parts.write(tmp_path / "parts.txt") == len(found) + 3             # and Python, and the two fonts
    text = (tmp_path / "parts.txt").read_text(encoding="utf-8")
    assert "Permission is hereby granted" in text and "SIL OPEN FONT LICENSE" in text.upper()


def test_a_library_that_is_not_open_source_stops_the_build(tmp_path, monkeypatch):
    from scripts import open_source_parts as parts
    monkeypatch.setattr(parts, "license_of", lambda d: "All rights reserved")
    with pytest.raises(SystemExit, match="not allowed in Lite"):
        parts.write(tmp_path / "parts.txt")


@pytest.mark.parametrize("ver, four", [("1.2.0", "1.2.0.0"), ("1.2.0-test4", "1.2.0.0"), ("2.0", "2.0.0.0")])
def test_windows_gets_four_numbers(ver, four):
    from scripts import build_executable
    assert build_executable.numbers(ver) == four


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


def test_an_update_clears_the_old_programs_files_and_nothing_of_theirs():
    script = (Path(__file__).resolve().parent.parent / "installer" / "AlwaysOnAgentLite.iss").read_text(encoding="utf-8")
    deleted = [x for x in script.split("[InstallDelete]")[1].split("[Files]")[0].splitlines() if x.startswith("Type:")]
    assert deleted == ['Type: filesandordirs; Name: "{app}\\_internal"']
