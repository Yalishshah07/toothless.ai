"""Local voice command intent parser (short commands only — no dictation / no live voice chat)."""

from __future__ import annotations

import re
from typing import Literal

CommandIntent = Literal["check", "hint", "explain", "quiz", "stats", "mute", "unmute", "unknown"]

PATTERNS: list[tuple[CommandIntent, str]] = [
    ("unmute", r"\b(unmute|sound on|speak|roar)\b"),
    ("mute", r"\b(mute|quiet|silence|shh|sound off)\b"),
    ("stats", r"\b(token|tokens|stats|usage|budget|xp|streak)\b"),
    ("quiz", r"\b(quiz|test me|challenge)\b"),
    ("explain", r"\b(explain|what does|why is)\b"),
    ("hint", r"\b(hint|clue|nudge|help me)\b"),
    ("check", r"\b(check|review|bug|wrong|mistake|debug|look at)\b"),
]


def parse_voice_command(transcript: str) -> dict[str, str]:
    """Map a short transcribed voice command to a Toothless action."""
    cleaned = transcript.strip().lower()
    for intent, pattern in PATTERNS:
        if re.search(pattern, cleaned):
            return {"intent": intent, "raw": transcript}
    return {"intent": "unknown", "raw": transcript}


def transcribe_audio_local(audio_path: str, model_size: str = "tiny") -> str:
    """Optional local transcription using faster-whisper (zero Gemini tokens).

    Install optional deps from requirements.txt to enable.
    """
    from faster_whisper import WhisperModel  # type: ignore

    model = WhisperModel(model_size, device="cpu", compute_type="int8")
    segments, _ = model.transcribe(audio_path, beam_size=1)
    return " ".join(seg.text.strip() for seg in segments).strip()
