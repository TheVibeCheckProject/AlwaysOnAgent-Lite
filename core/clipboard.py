"""Putting a longer text in at once, by pasting, and leaving the clipboard exactly as it was.

Typing 200 words key by key takes the best part of a minute, and in a chat box every new line would press Enter and
send it. Windows-only.
"""
from __future__ import annotations

import ctypes
import logging
import time
from typing import Dict, Optional

logger = logging.getLogger("Clipboard")

_TEXT = 13                                                   # CF_UNICODETEXT
# Kept by Windows as handles to drawings, not as plain memory. Pictures also come as plain memory (CF_DIB), so they
# aren't lost
_NOT_MEMORY = {2, 3, 9, 14, 0x80, 0x82, 0x83, 0x8E}
_MOST = 64 * 1024 * 1024


def _api():
    from ctypes import wintypes as w
    u, k = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    for f, args, res in ((u.OpenClipboard, [w.HWND], w.BOOL), (u.EmptyClipboard, [], w.BOOL), (u.CloseClipboard, [], w.BOOL),
                         (u.EnumClipboardFormats, [w.UINT], w.UINT), (u.GetClipboardData, [w.UINT], w.HANDLE),
                         (u.SetClipboardData, [w.UINT, w.HANDLE], w.HANDLE),
                         (u.RegisterClipboardFormatW, [w.LPCWSTR], w.UINT),
                         (k.GlobalAlloc, [w.UINT, ctypes.c_size_t], w.HGLOBAL), (k.GlobalLock, [w.HGLOBAL], w.LPVOID),
                         (k.GlobalUnlock, [w.HGLOBAL], w.BOOL), (k.GlobalSize, [w.HGLOBAL], ctypes.c_size_t)):
        f.argtypes, f.restype = args, res
    return u, k


def _open(u) -> bool:
    for _ in range(20):                                      # another program may have it open for a moment
        if u.OpenClipboard(None):
            return True
        time.sleep(0.05)
    return False


def read() -> Optional[Dict[int, bytes]]:
    """Everything on the clipboard, or None when it can't all be kept (so it mustn't be replaced)."""
    u, k = _api()
    if not _open(u):
        return None
    try:
        out: Dict[int, bytes] = {}
        kind = 0
        while kind := u.EnumClipboardFormats(kind):
            if kind in _NOT_MEMORY:
                continue
            handle = u.GetClipboardData(kind)
            size = k.GlobalSize(handle) if handle else 0
            at = k.GlobalLock(handle) if size else None
            if not at:
                continue
            try:
                out[kind] = ctypes.string_at(at, size)
            finally:
                k.GlobalUnlock(handle)
            if sum(map(len, out.values())) > _MOST:
                return None
        return out
    finally:
        u.CloseClipboard()


def write(data: Dict[int, bytes], private: bool = False) -> bool:
    """Replaces what's on it. private: kept out of Windows' clipboard history and other devices."""
    u, k = _api()
    if private:
        data = {**data, u.RegisterClipboardFormatW("ExcludeClipboardContentFromMonitorProcessing"): b"\0"}
    if not _open(u):
        return False
    try:
        u.EmptyClipboard()
        for kind, body in data.items():
            handle = k.GlobalAlloc(0x0002, max(1, len(body)))    # movable: Windows owns it once it's set
            at = k.GlobalLock(handle) if handle else None
            if not at:
                return False
            ctypes.memmove(at, body, len(body))
            k.GlobalUnlock(handle)
            u.SetClipboardData(kind, handle)
        return True
    finally:
        u.CloseClipboard()


def paste(text: str, press, landed) -> bool:
    """Puts `text` in by pasting: press() presses Ctrl + V, landed() waits for it to show. Then the clipboard goes back
    to how it was. False when it couldn't be used at all, and nothing was pasted."""
    try:
        before = read()
        if before is None or not write({_TEXT: text.replace("\n", "\r\n").encode("utf-16-le") + b"\0\0"}, private=True):
            return False
    except Exception as e:
        logger.warning("The clipboard couldn't be used: %s", e)
        return False
    try:
        press()
        landed()
        return True
    finally:
        try:
            write(before)
        except Exception as e:
            logger.warning("The clipboard couldn't be put back: %s", e)
