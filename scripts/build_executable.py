"""Builds Lite for Windows: the app, then the installer people download.

    python scripts/build_executable.py

1. PyInstaller packs run.py, Python and every library into dist/AlwaysOnAgent-Lite/ (a folder: it starts faster than
   one big .exe). Nobody needs Python installed to run it.
2. Inno Setup wraps that folder into dist/AlwaysOnAgent-Lite-Setup-<version>.exe: the usual Next, Next, Install
   wizard, no admin rights needed, with a Start menu entry, an optional desktop shortcut, and (on by default) "start
   when I turn on my computer", which starts Lite quietly in the tray.

Only files git tracks go in from static/, so experiments lying in the working folder (test screenshots and the like)
stay out. Needs: pip install pyinstaller, and Inno Setup 6 (winget install JRSoftware.InnoSetup).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import re
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
BUILD = BASE_DIR / "build"
STAGE = BUILD / "stage"
DIST = BASE_DIR / "dist"
NAME = "AlwaysOnAgent-Lite"

sys.path.insert(0, str(BASE_DIR))


def version() -> str:
    """The version in core/version.py, the one place it's written. Read as text, so the build doesn't import Lite."""
    text = (BASE_DIR / "core" / "version.py").read_text(encoding="utf-8")
    m = re.search(r'^__version__\s*=\s*"([^"]+)"', text, re.M)
    if not m:
        raise SystemExit("No __version__ found in core/version.py")
    return m.group(1)


def stage_static() -> Path:
    """static/ as git tracks it (falls back to the whole folder without git)."""
    target = STAGE / "static"
    shutil.rmtree(target, ignore_errors=True)
    try:
        files = subprocess.run(["git", "ls-files", "static"], cwd=BASE_DIR, capture_output=True, text=True,
                               check=True).stdout.split()
    except Exception:
        files = []
    if not files:
        shutil.copytree(BASE_DIR / "static", target)
        return target
    for rel in files:
        dest = STAGE / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(BASE_DIR / rel, dest)
    return target


def make_icon() -> Path:
    from core.tray_icon import save_ico

    icon = STAGE / "lite.ico"
    icon.parent.mkdir(parents=True, exist_ok=True)
    save_ico(icon)
    return icon


def numbers(ver: str) -> str:
    """"1.2.0-test1" -> "1.2.0.0": Windows wants four numbers."""
    return ".".join((re.findall(r"\d+", ver.split("-")[0]) + ["0"] * 4)[:4])


def version_file(ver: str) -> Path:
    """What Windows shows under the program's Properties > Details."""
    four = numbers(ver)
    words = {"CompanyName": "The Vibe Check Project", "FileDescription": "AlwaysOnAgent Lite", "FileVersion": ver,
             "InternalName": NAME, "LegalCopyright": "The Vibe Check Project. MIT License.",
             "OriginalFilename": f"{NAME}.exe", "ProductName": "AlwaysOnAgent Lite", "ProductVersion": ver}
    pairs = ", ".join(f"StringStruct({k!r}, {v!r})" for k, v in words.items())
    to = STAGE / "version.txt"
    to.write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers=({four.replace('.', ', ')}), prodvers=({four.replace('.', ', ')})),
  kids=[StringFileInfo([StringTable('040904B0', [{pairs}])]), VarFileInfo([VarStruct('Translation', [1033, 1200])])])
""", encoding="utf-8")
    return to


def build_app(static_dir: Path, icon: Path) -> Path:
    print("Building the app with PyInstaller...")
    cmd = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--windowed",
        "--name", NAME, "--icon", str(icon), "--version-file", str(version_file(version())),
        "--distpath", str(DIST), "--workpath", str(BUILD / "pyinstaller"), "--specpath", str(BUILD),
        "--add-data", f"{static_dir}{os.pathsep}static",
        "--add-data", f"{BASE_DIR / 'core' / 'starters'}{os.pathsep}core/starters",       # the lessons Lite comes with
        # uvicorn picks its pieces at run time, and pystray its Windows backend: name them so they're packed
        "--collect-submodules", "uvicorn", "--collect-submodules", "ddgs",
        "--hidden-import", "pystray._win32",
        # "Where is…?" (core/screen_read.py): Windows' accessibility list (uiautomation ships its own DLLs in bin/,
        # and makes COM wrappers with comtypes at run time) and Windows' OCR (winrt, loaded by name)
        "--collect-all", "uiautomation", "--collect-submodules", "comtypes", "--collect-all", "winrt",
        # Pulled in by libraries for features Lite doesn't use; nothing in Lite imports them
        "--exclude-module", "matplotlib", "--exclude-module", "numpy", "--exclude-module", "tkinter",
        str(BASE_DIR / "run.py"),
    ]
    subprocess.check_call(cmd, cwd=BASE_DIR)
    app_dir = DIST / NAME
    trim_google(app_dir)
    from scripts.open_source_parts import write
    print(f"Open source parts listed: {write(app_dir / 'OPEN-SOURCE-PARTS.txt')}")
    return app_dir


# Google's client library carries a description of every Google API (500+ files, ~90 MB); Lite calls only these
GOOGLE_APIS_USED = {"gmail.v1.json", "calendar.v3.json"}


def trim_google(app_dir: Path) -> None:
    docs = app_dir / "_internal" / "googleapiclient" / "discovery_cache" / "documents"
    if not docs.is_dir():
        return
    for f in docs.glob("*.json"):
        if f.name not in GOOGLE_APIS_USED:
            f.unlink()


def find_iscc() -> str | None:
    for candidate in (
        shutil.which("ISCC"),
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
        Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
        Path(r"C:\Program Files\Inno Setup 6\ISCC.exe"),
    ):
        if candidate and Path(candidate).exists():
            return str(candidate)
    return None


def build_installer(app_dir: Path, icon: Path, ver: str) -> Path | None:
    iscc = find_iscc()
    if not iscc:
        print("Inno Setup isn't installed, so no installer was made (winget install JRSoftware.InnoSetup).")
        return None
    print("Building the installer with Inno Setup...")
    subprocess.check_call([
        iscc, "/Q",
        f"/DMyAppVersion={ver}", f"/DMyAppNumbers={numbers(ver)}", f"/DSourceDir={app_dir}", f"/DIconFile={icon}", f"/DOutputDir={DIST}",
        str(BASE_DIR / "installer" / "AlwaysOnAgentLite.iss"),
    ])
    return DIST / f"{NAME}-Setup-{ver}.exe"


def build():
    if sys.platform != "win32":
        sys.exit("The installer is Windows-only for now.")
    ver = version()
    icon = make_icon()
    app_dir = build_app(stage_static(), icon)
    print(f"App: {app_dir}")
    installer = build_installer(app_dir, icon, ver)
    if installer:
        print(f"Installer: {installer}")


if __name__ == "__main__":
    try:
        build()
    except subprocess.CalledProcessError as e:
        print(f"\nBuild failed with exit code {e.returncode}")
        sys.exit(e.returncode)
