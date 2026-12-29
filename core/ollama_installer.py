"""Ollama installer, service manager, and semantic embedding helper for AlwaysOnAgent Lite."""
from __future__ import annotations

import json
import logging
import math
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
import sys
from typing import Any, Callable, Dict, List, Optional, Sequence

logger = logging.getLogger("OllamaInstaller")

def ollama_base_url(host: Optional[str] = None) -> str:
    """Where Ollama answers, from OLLAMA_HOST the way Ollama itself reads it. People set it to a bare address
    ("0.0.0.0", "127.0.0.1:11434", ":11434"), not a URL: the scheme and port are filled in, and 0.0.0.0 (listen
    everywhere) is reached at 127.0.0.1."""
    raw = (os.environ.get("OLLAMA_HOST", "") if host is None else host).strip().rstrip("/")
    parts = urllib.parse.urlsplit(raw if "://" in raw else f"http://{raw}")
    # Ollama's own defaults: 11434 for a bare address, the scheme's usual port when one is written out
    default_port = {"http": 80, "https": 443}.get(parts.scheme, 11434) if "://" in raw else 11434
    try:
        port = parts.port or default_port
    except ValueError:                            # not a number after the colon
        port = default_port
    hostname = parts.hostname or "127.0.0.1"
    if hostname in ("0.0.0.0", "::"):
        hostname = "127.0.0.1"
    if ":" in hostname:                           # IPv6 goes in brackets in a URL
        hostname = f"[{hostname}]"
    return f"{parts.scheme or 'http'}://{hostname}:{port}"


OLLAMA_BASE_URL = ollama_base_url()
DEFAULT_EMBED_MODEL = "all-minilm"  # Small (~120MB), fast, optimal for sentence embeddings


def find_ollama_executable() -> Optional[str]:
    """Find path to ollama binary if installed."""
    which_path = shutil.which("ollama")
    if which_path:
        return which_path

    # Check common Windows install locations
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    if local_app_data:
        cand = Path(local_app_data) / "Programs" / "Ollama" / "ollama.exe"
        if cand.exists():
            return str(cand)

    prog_files = os.environ.get("ProgramFiles", "")
    if prog_files:
        cand = Path(prog_files) / "Ollama" / "ollama.exe"
        if cand.exists():
            return str(cand)

    return None


def is_ollama_running() -> bool:
    """Check if the Ollama server is responding to API requests."""
    try:
        req = urllib.request.Request(f"{OLLAMA_BASE_URL}/api/version", headers={"User-Agent": "AlwaysOnLite/1.0"})
        with urllib.request.urlopen(req, timeout=3) as resp:
            return resp.status == 200
    except Exception:
        return False


def start_ollama_service() -> bool:
    """Attempt to start the local Ollama background server if not already running."""
    if is_ollama_running():
        return True

    exe = find_ollama_executable()
    if not exe:
        return False

    try:
        # Start detached background process
        creationflags = 0
        if os.name == "nt":
            creationflags = subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS

        subprocess.Popen(
            [exe, "serve"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
        )

        # Wait up to 10 seconds for server to respond
        for _ in range(20):
            time.sleep(0.5)
            if is_ollama_running():
                return True
    except Exception as e:
        logger.warning(f"Failed to start Ollama server: {e}")

    return False


def is_model_available(model_name: str = DEFAULT_EMBED_MODEL) -> bool:
    """Check if the embedding model is already downloaded in Ollama."""
    try:
        req = urllib.request.Request(f"{OLLAMA_BASE_URL}/api/tags", headers={"User-Agent": "AlwaysOnLite/1.0"})
        with urllib.request.urlopen(req, timeout=4) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            models = [m.get("name", "") for m in data.get("models", [])]
            return any(model_name in m for m in models)
    except Exception:
        return False


def pull_model(model_name: str = DEFAULT_EMBED_MODEL, progress_cb: Optional[Callable[[str], None]] = None) -> bool:
    """Pull the specified model via Ollama REST API."""
    if not is_ollama_running():
        if not start_ollama_service():
            return False

    if is_model_available(model_name):
        return True

    try:
        if progress_cb:
            progress_cb(f"Pulling model '{model_name}'...")
        req = urllib.request.Request(
            f"{OLLAMA_BASE_URL}/api/pull",
            data=json.dumps({"name": model_name, "stream": False}).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": "AlwaysOnLite/1.0"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=300) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data.get("status") == "success" or is_model_available(model_name)
    except Exception as e:
        logger.error(f"Error pulling model {model_name}: {e}")
        return False


def install_ollama_windows(progress_cb: Optional[Callable[[str], None]] = None) -> bool:
    """Download and run the official Windows Ollama installer silently."""
    if find_ollama_executable():
        return True

    installer_url = "https://ollama.com/download/OllamaSetup.exe"
    installer_path = Path(os.environ.get("TEMP", "/tmp")) / "OllamaSetup.exe"

    try:
        if progress_cb:
            progress_cb("Downloading Ollama installer...")
        urllib.request.urlretrieve(installer_url, installer_path)

        if progress_cb:
            progress_cb("Running Ollama installation...")
        # Run installer silently
        subprocess.run([str(installer_path), "/silent"], check=False, timeout=180)
        time.sleep(3.0)

        # Cleanup installer
        try:
            installer_path.unlink(missing_ok=True)
        except Exception:
            pass

        return find_ollama_executable() is not None
    except Exception as e:
        logger.error(f"Failed to install Ollama: {e}")
        return False


def setup_semantic_memory(progress_cb: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
    """Complete setup pipeline for semantic memory: install Ollama, start service, pull embed model."""
    # Step 1: Ensure executable exists
    if not find_ollama_executable():
        if sys.platform != "win32":
            # The automatic install is the Windows installer; elsewhere Ollama is installed by hand
            return {"success": False, "error": "Install Ollama from https://ollama.com/download, then turn this on "
                                               "again."}
        if progress_cb:
            progress_cb("Installing Ollama on your system...")
        ok = install_ollama_windows(progress_cb)
        if not ok:
            return {"success": False, "error": "Could not install Ollama automatically."}

    # Step 2: Ensure server is running
    if progress_cb:
        progress_cb("Starting Ollama background service...")
    if not is_ollama_running():
        if not start_ollama_service():
            return {"success": False, "error": "Could not start Ollama service."}

    # Step 3: Pull model
    if progress_cb:
        progress_cb(f"Downloading lightweight embedding model ({DEFAULT_EMBED_MODEL})...")
    pulled = pull_model(DEFAULT_EMBED_MODEL, progress_cb)
    if not pulled:
        return {"success": False, "error": f"Failed to pull model '{DEFAULT_EMBED_MODEL}'."}

    if progress_cb:
        progress_cb("Semantic memory is ready!")
    return {"success": True, "model": DEFAULT_EMBED_MODEL}


def get_embedding(text: str, model_name: str = DEFAULT_EMBED_MODEL) -> Optional[List[float]]:
    """Get vector embedding for a piece of text from Ollama."""
    if not is_ollama_running():
        return None

    try:
        req = urllib.request.Request(
            f"{OLLAMA_BASE_URL}/api/embeddings",
            data=json.dumps({"model": model_name, "prompt": text}).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": "AlwaysOnLite/1.0"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data.get("embedding")
    except Exception as e:
        logger.debug(f"Failed to get embedding from Ollama: {e}")
        return None


def cosine_similarity(v1: Sequence[float], v2: Sequence[float]) -> float:
    """Compute cosine similarity between two vector lists."""
    if not v1 or not v2 or len(v1) != len(v2):
        return 0.0
    dot = sum(a * b for a, b in zip(v1, v2))
    norm1 = math.sqrt(sum(a * a for a in v1))
    norm2 = math.sqrt(sum(b * b for b in v2))
    if norm1 == 0.0 or norm2 == 0.0:
        return 0.0
    return dot / (norm1 * norm2)
