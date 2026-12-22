"""Microphone input for Toothless voice commands and local prompt dictation."""

from __future__ import annotations

import json
import math
import os
import threading
import time
import urllib.request
from typing import Callable

API_URL = os.getenv("TOOTHLESS_API_URL", "http://127.0.0.1:8765")
SAMPLE_RATE = 16000
_whisper_model = None


def _get_whisper(*, local_files_only: bool = False):
    global _whisper_model
    if _whisper_model is None:
        from faster_whisper import WhisperModel  # type: ignore

        _whisper_model = WhisperModel(
            "tiny.en", device="cpu", compute_type="int8", local_files_only=local_files_only
        )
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


def _transcribe_prompt(chunks) -> tuple[bool, str]:
    if not chunks:
        return False, "No audio recorded. Check your microphone."
    try:
        import numpy as np

        audio_1d = np.concatenate(chunks).reshape(-1)
        if not audio_1d.size:
            return False, "No audio recorded. Check your microphone."
        model = _get_whisper(local_files_only=True)
        segments, _ = model.transcribe(audio_1d, beam_size=1, vad_filter=True)
        transcript = " ".join(s.text.strip() for s in segments if s.text.strip())
    except ImportError:
        return False, "Local transcription requires numpy and faster-whisper."
    except Exception as exc:
        return False, f"Local transcription failed. Check the cached tiny.en model: {exc}"
    if not transcript:
        return False, "No speech detected. Try speaking closer to the microphone."
    return True, transcript


class VoicePromptRecorder:
    """Capture one microphone clip at a time for local prompt transcription."""

    MAX_DURATION = 30

    def __init__(self):
        self._control = threading.Lock()
        self._lock = threading.Lock()
        self._stream = None
        self._recording = False
        self._chunks = []
        self._frames = 0

    @property
    def is_recording(self) -> bool:
        with self._lock:
            return self._recording

    def start(self) -> tuple[bool, str]:
        with self._control:
            if self._stream is not None:
                return False, "Stop the current recording before starting another."
            try:
                import sounddevice as sd
            except Exception as exc:
                return False, f"Microphone input requires sounddevice: {exc}"

            limit = self.MAX_DURATION * SAMPLE_RATE

            def capture(indata, frames, time_info, status):
                with self._lock:
                    if not self._recording:
                        raise sd.CallbackStop
                    count = min(frames, limit - self._frames)
                    if count:
                        self._chunks.append(indata[:count].copy())
                        self._frames += count
                    if self._frames == limit:
                        self._recording = False
                        raise sd.CallbackStop

            try:
                self._stream = sd.InputStream(
                    samplerate=SAMPLE_RATE, channels=1, dtype="float32", callback=capture
                )
                with self._lock:
                    self._chunks = []
                    self._frames = 0
                    self._recording = True
                self._stream.start()
            except Exception as exc:
                with self._lock:
                    self._recording = False
                if self._stream is not None:
                    try:
                        self._stream.close()
                    except Exception as close_error:
                        return False, f"Could not start or close the microphone: {close_error}"
                    finally:
                        self._stream = None
                return False, f"Could not start the microphone: {exc}"
        return True, "Recording."

    def stop_and_transcribe(self) -> tuple[bool, str]:
        with self._control:
            stream = self._stream
            if stream is None:
                return False, "No recording to transcribe."
            try:
                try:
                    stream.stop()
                finally:
                    stream.close()
            except Exception as exc:
                return False, f"Could not finish microphone recording: {exc}"
            finally:
                self._stream = None
                with self._lock:
                    self._recording = False
                    chunks, self._chunks = self._chunks, []
        return _transcribe_prompt(chunks)
