"""Local file and document access helper for AlwaysOnAgent Lite.

Only the user's Documents, Desktop and Downloads folders, and never Lite's own settings folder: the agent decides what
to read, and what it reads can come from an email or a web page, so a path it's handed must not reach the API keys in
~/.alwayson_lite or anything else on the computer.
"""
from __future__ import annotations

import os
import re
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, Iterator, List
from xml.etree import ElementTree

from core.config import CONFIG_DIR, load_config

SUPPORTED_EXTENSIONS = {
    ".txt", ".md", ".markdown", ".py", ".json", ".csv",
    ".log", ".html", ".css", ".js", ".pdf", ".rst", ".docx",
}

# Folders never searched or read: tool and build folders (huge, never documents) and app data
SKIP_DIRS = {"node_modules", "venv", ".venv", "__pycache__", "site-packages", "AppData"}

_DOCX_MAX_XML = 20 * 1024 * 1024          # word/document.xml larger than this isn't read (a zip bomb, or not a doc)


def get_default_document_dirs() -> List[Path]:
    """Return standard user document directories."""
    home = Path.home()
    dirs = [
        home / "Documents",
        home / "Desktop",
        home / "Downloads",
    ]
    return [d for d in dirs if d.exists()]


def is_local_files_enabled() -> bool:
    cfg = load_config()
    return bool(cfg.get("integrations", {}).get("local_files", {}).get("enabled", False))


def _skipped(name: str) -> bool:
    return name.startswith(".") or name in SKIP_DIRS


def _walk_documents(base_dir: Path) -> Iterator[Path]:
    """Every supported file under base_dir, skipping hidden and tool folders without descending into them."""
    for root, dirs, files in os.walk(base_dir):
        dirs[:] = [d for d in dirs if not _skipped(d)]           # pruned in place, so os.walk never goes in
        for f in files:
            if Path(f).suffix.lower() in SUPPORTED_EXTENSIONS:
                yield Path(root) / f


def is_readable_path(path: Path) -> bool:
    """True only for a file inside Documents, Desktop or Downloads (after following links), outside Lite's settings
    folder, and not inside a hidden or tool folder there."""
    try:
        real = path.resolve(strict=True)
    except (OSError, RuntimeError):
        return False
    try:
        if real.is_relative_to(CONFIG_DIR.resolve()):
            return False
    except OSError:
        return False
    for base in get_default_document_dirs():
        base = base.resolve()
        if real.is_relative_to(base):
            inner = real.relative_to(base).parts[:-1]
            return not any(_skipped(part) for part in inner)
    return False


def search_documents(query: str, max_results: int = 10) -> List[Dict[str, Any]]:
    """Files in the document folders whose name contains the query (names only; contents aren't searched)."""
    if not is_local_files_enabled():
        return []

    q = query.lower().strip()
    if not q:
        return []

    results: List[Dict[str, Any]] = []
    for base_dir in get_default_document_dirs():
        try:
            for full_path in _walk_documents(base_dir):
                if q not in full_path.name.lower():
                    continue
                try:
                    stat = full_path.stat()
                except OSError:
                    continue
                results.append({
                    "path": str(full_path),
                    "filename": full_path.name,
                    "size": stat.st_size,
                    "modified": stat.st_mtime,
                    "matched_on": "filename",
                })
                if len(results) >= max_results:
                    return results
        except OSError:
            continue

    return results


def _docx_text(p: Path) -> str:
    """The text of a Word document: its paragraphs, from word/document.xml inside the .docx (a zip)."""
    with zipfile.ZipFile(p) as z:
        info = z.getinfo("word/document.xml")
        if info.file_size > _DOCX_MAX_XML:
            raise ValueError("the document is too large to read")
        root = ElementTree.fromstring(z.read(info))
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    paragraphs = []
    for para in root.iter(f"{ns}p"):
        parts = []
        for node in para.iter():
            if node.tag == f"{ns}t" and node.text:
                parts.append(node.text)
            elif node.tag == f"{ns}tab":
                parts.append("\t")
            elif node.tag in (f"{ns}br", f"{ns}cr"):
                parts.append("\n")
        paragraphs.append("".join(parts))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(paragraphs)).strip()


def read_document_content(filepath: str, max_chars: int = 6000) -> str:
    """Read textual content from a local document file safely."""
    if not is_local_files_enabled():
        return "Error: Local file access is not enabled. Turn on Files on this computer under Connections."

    p = Path(filepath).expanduser()
    if not p.exists():
        return f"Error: File '{filepath}' does not exist."
    if not p.is_file():
        return f"Error: '{filepath}' is not a file."
    if not is_readable_path(p):
        return (f"Error: '{filepath}' is outside the folders Lite may read "
                "(Documents, Desktop and Downloads).")
    p = p.resolve()

    ext = p.suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        return f"Error: File type '{ext}' is not supported for reading."

    # Handle PDF
    if ext == ".pdf":
        try:
            import pypdf
            reader = pypdf.PdfReader(str(p))
            text_parts = []
            for page in reader.pages[:10]:
                t = page.extract_text()
                if t:
                    text_parts.append(t)
            return "\n".join(text_parts)[:max_chars]
        except Exception as e:
            return f"Error reading PDF content: {e}"

    # Handle Word documents (a zip of XML, not text)
    if ext == ".docx":
        try:
            return _docx_text(p)[:max_chars]
        except Exception as e:
            return f"Error reading Word document '{p.name}': {e}"

    # Handle standard text files
    try:
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            return f.read(max_chars)
    except Exception as e:
        return f"Error reading file '{p.name}': {e}"


def get_recent_documents(days: int = 7, limit: int = 15) -> List[Dict[str, Any]]:
    """List documents modified within the last N days."""
    if not is_local_files_enabled():
        return []

    cutoff = time.time() - (days * 86400.0)
    docs = []
    for base_dir in get_default_document_dirs():
        try:
            for p in _walk_documents(base_dir):
                try:
                    stat = p.stat()
                except OSError:
                    continue
                if stat.st_mtime >= cutoff:
                    docs.append({
                        "path": str(p),
                        "filename": p.name,
                        "size": stat.st_size,
                        "modified": stat.st_mtime,
                    })
        except OSError:
            continue

    docs.sort(key=lambda x: x["modified"], reverse=True)
    return docs[:limit]


def documents_modified_since(query: str, since: float, max_results: int = 3) -> List[Dict[str, Any]]:
    """Files whose name contains the query and that changed after `since` (a timestamp): fresh evidence for an open
    loop (core/proactive.py), not a file that was already there."""
    return [d for d in search_documents(query, max_results=50) if d["modified"] > since][:max_results]
