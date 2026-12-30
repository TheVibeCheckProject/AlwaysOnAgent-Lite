"""Reads a lesson's steps aloud, with the voices that come with Windows. The words never leave the computer, it costs
nothing, and it works with no internet.

One voice for the app's lifetime. say() returns at once (making the sound takes a moment, in a thread of its own), and a
newer say() or a stop() silences the last one, wherever it had got to."""
from __future__ import annotations

import asyncio
import ctypes
import io
import logging
import re
import sys
import threading
import time
import wave
from typing import Callable, Dict, List, Optional

from core.config import load_config

logger = logging.getLogger("Voice")

SPEEDS = {"slow": 0.8, "normal": 0.95, "fast": 1.2}               # normal is a touch slower than Windows' own pace
FAVORITE = "Zira"                                                 # the one Lite starts with
SAMPLE = "Hello! I can read each step to you, like this. Click Accessibility, on the left."

# As people say them: a voice reads "Ctrl+V" as letters
_SAID = [(re.compile(p, re.I), w) for p, w in (
    (r"\bctrl\s*\+\s*", "control "), (r"\bctrl\b", "control"), (r"\balt\s*\+\s*", "alt "), (r"\besc\b", "escape"),
    (r"\bwi-?fi\b", "wye-fye"), (r"\bUSB\b", "U S B"), (r"\s*[\u2192>]\s*", ", then "))]


def spoken(text: str) -> str:
    for pattern, words in _SAID:
        text = pattern.sub(words, text or "")
    return " ".join(text.split())


def _windows_voices() -> Dict[str, object]:
    """Windows' voices by name ("Zira"), those for this computer's own language first. Empty where there are none."""
    if sys.platform != "win32":
        return {}
    try:
        from winrt.windows.media.speechsynthesis import SpeechSynthesizer
        own = SpeechSynthesizer.default_voice.language[:2]
        voices = sorted(SpeechSynthesizer.all_voices, key=lambda v: v.language[:2] != own)
        return {v.display_name.replace("Microsoft ", ""): v for v in voices}
    except Exception as e:
        logger.info("No voices to read with: %s", e)
        return {}


def names() -> List[str]:
    return list(_windows_voices())


def _make(text: str, name: str, speed: float) -> bytes:
    """The words as a sound (a whole .wav), or b"" when there's no voice."""
    voices = _windows_voices()
    if not voices:
        return b""
    from winrt.windows.media.speechsynthesis import SpeechSynthesizer
    from winrt.windows.storage.streams import DataReader

    async def make() -> bytes:
        maker = SpeechSynthesizer()
        maker.voice = voices.get(name) or voices.get(FAVORITE) or next(iter(voices.values()))
        maker.options.speaking_rate = speed
        stream = await maker.synthesize_text_to_stream_async(text)
        reader = DataReader(stream.get_input_stream_at(0))
        await reader.load_async(stream.size)
        sound = bytearray(stream.size)
        reader.read_bytes(sound)
        return bytes(sound)
    return asyncio.run(make())


def _play(sound: Optional[bytes]) -> None:
    """Plays it and returns at once; None stops whatever is playing. Windows reads the sound as it goes, so whoever calls
    this keeps it until the next one."""
    flags = 0x0001 | 0x0002 | 0x0004                              # SND_ASYNC | SND_NODEFAULT | SND_MEMORY
    ctypes.WinDLL("winmm").PlaySoundW(sound, None, flags if sound else 0)


def _seconds(sound: bytes) -> float:
    try:
        with wave.open(io.BytesIO(sound)) as w:
            return w.getnframes() / w.getframerate()
    except (wave.Error, EOFError):
        return 0.0


class Voice:
    def __init__(self, make: Callable[[str, str, float], bytes] = _make, play=_play):
        self._make, self._play = make, play
        self._turn, self._sound, self._until = 0, None, 0.0
        self._any: Optional[bool] = None
        self._lock = threading.Lock()

    def say(self, text: str) -> None:
        """Reads it out, if they've asked for that (Settings > On-screen help)."""
        cfg = load_config().get("point_me") or {}
        if cfg.get("aloud"):
            self.read(text, cfg.get("voice") or "", cfg.get("speed") or "normal")

    def again(self, text: str) -> None:
        """Reads it because they pressed the loudspeaker, whether or not steps are read by themselves."""
        cfg = load_config().get("point_me") or {}
        self.read(text, cfg.get("voice") or "", cfg.get("speed") or "normal")

    def ready(self) -> bool:
        """Whether there's a voice on this computer to read with."""
        if self._any is None:
            self._any = bool(names())
        return self._any

    def talking(self) -> bool:
        with self._lock:
            return self._sound is not None and time.monotonic() < self._until

    def read(self, text: str, name: str = "", speed: str = "normal") -> None:
        turn = self.stop()
        if text:
            threading.Thread(target=self._read, args=(spoken(text), name, SPEEDS.get(speed, SPEEDS["normal"]), turn),
                             name="voice", daemon=True).start()

    def _read(self, text: str, name: str, speed: float, turn: int) -> None:
        try:
            sound = self._make(text, name, speed)
            with self._lock:
                if sound and turn == self._turn:                  # not silenced, or on to something newer, meanwhile
                    self._sound, self._until = sound, time.monotonic() + _seconds(sound)
                    self._play(sound)
        except Exception as e:                                    # a lesson goes on without its voice
            logger.warning("Couldn't read aloud: %s", e)

    def stop(self) -> int:
        with self._lock:
            self._turn += 1
            if self._sound is not None:
                try:
                    self._play(None)
                except Exception as e:
                    logger.warning("Couldn't stop the voice: %s", e)
                self._sound = None
            return self._turn


VOICE = Voice()
