"""Push-to-talk local voice command helper for Toothless (NO dictation / NO live chat).

Records a short 3.5-second audio clip from the default microphone, transcribes
locally with faster-whisper ('tiny.en', zero Gemini tokens), and sends the
short command to http://127.0.0.1:8765/voice-command.
"""

from __future__ import annotations

import json
import os
import urllib.request
from typing import Callable

API_URL = os.getenv("TOOTHLESS_API_URL", "http://127.0.0.1:8765")
SAMPLE_RATE = 16000
_whisper_model = None


def _get_whisper():
    global _whisper_model
    if _whisper_model is None:
        from faster_whisper import WhisperModel  # type: ignore

        _whisper_model = WhisperModel("tiny.en", device="cpu", compute_type="int8")
    return _whisper_model


def record_and_send(
    duration: float = 3.5,
    on_status: Callable[[str], None] | None = None,
) -> tuple[bool, str]:
    """Record a short voice command, transcribe locally, and trigger /voice-command."""
    try:
        import numpy as np  # type: ignore
        import sounddevice as sd  # type: ignore
    except Exception:
        return False, "Voice packages not installed yet (sounddevice / faster-whisper)."

    try:
        if on_status:
            on_status("Listening (3.5s)... say: check, hint, explain, quiz, stats, mute")
        audio = sd.rec(int(duration * SAMPLE_RATE), samplerate=SAMPLE_RATE, channels=1, dtype="float32")
        sd.wait()

        # Pass float32 numpy array directly to faster-whisper (bypasses PyAV completely,
        # fixing "open() got an unexpected keyword argument 'metadata_errors'" and faster!)
        audio_1d = np.asarray(audio, dtype=np.float32).reshape(-1)
        if audio_1d.size == 0:
            return False, "No audio recorded — check your microphone."

        if on_status:
            on_status("Decoding command locally...")
        model = _get_whisper()
        segments, _ = model.transcribe(audio_1d, beam_size=1, vad_filter=True)
        transcript = " ".join(s.text.strip() for s in segments).strip()

        if not transcript:
            return False, "Didn't catch that — try speaking closer to the mic."

        payload = json.dumps({"transcript": transcript}).encode("utf-8")
        req = urllib.request.Request(
            f"{API_URL}/voice-command",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        msg = data.get("event", {}).get("message", f"Heard: '{transcript}'")
        return True, f"Heard: \"{transcript}\"\n{msg}"
    except Exception as exc:
        return False, f"Voice command error: {exc}"
