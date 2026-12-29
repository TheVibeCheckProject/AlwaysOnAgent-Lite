# Releasing Lite

The version is written in one place: `core/version.py`. `pyproject.toml` reads it, and `scripts/build_executable.py`
passes it to the installer, so the app, the wheel and `AlwaysOnAgent-Lite-Setup-<version>.exe` always agree.
`installer/AlwaysOnAgentLite.iss` has a fallback version for building it by hand; keep it the same.

1. Bump `__version__` in `core/version.py` (and the fallback in `installer/AlwaysOnAgentLite.iss`).
2. Add the release to `CHANGELOG.md` (move the Unreleased items under the new version and date) and rewrite
   `RELEASE_NOTES.md` for users.
3. In the README, update the version badge, the number of tests, and the tutorial link (it names the release its video is
   attached to). `scripts/readme_art.py` draws the README's artwork. Update the installer file name in the Windows steps (`AlwaysOnAgent-Lite-Setup-<version>.exe`) and the
   unzipped folder name in the Mac and Linux steps (`AlwaysOnAgent-Lite-<version>`).
4. Run the checks: `python -m pytest -q` and `python -m pyflakes run.py core server scripts tests`.
5. Build: `python scripts/build_executable.py`, then check the app runs (see DEVELOPING.md).
6. Commit, tag `v<version>`, push the tag, and attach `dist/AlwaysOnAgent-Lite-Setup-<version>.exe` to a GitHub release
   whose notes are `RELEASE_NOTES.md`. The tag starts `.github/workflows/release-tests.yml`, which runs the tests on
   Windows.

Lite asks GitHub for the latest release (`core/updates.py`) to tell people about new versions, so a release tagged
`v1.2.3` is offered to everyone on an older version. Mark test builds as pre-releases: Lite ignores those.
