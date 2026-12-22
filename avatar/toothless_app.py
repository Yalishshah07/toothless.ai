"""Toothless — Compact Edge-Peeking Desktop Pet (v0.4 - Nightscale Pixel Strips).

Features:
- Uses crisp 128px transparent Nightscale sprite strips (NEAREST scaling, zero blur)
- Peeks from the absolute RIGHT border of the screen using animated peek_side frames
- Hover over Toothless -> slides out + opens compact prompt bar (Write order, Mic, App, Mute, X)
- Mouse leaves (and not typing) -> slides back to peek at the border
- Idle for 60s -> Toothless runs & flies playfully around the screen
- Move mouse or type -> Toothless RUNS back to the right edge (never teleports!)
- Thought cloud pops up above Toothless for prompt replies & live VS Code checks
"""

from __future__ import annotations

import asyncio
import ctypes
import json
import os
import subprocess
import sys
import threading
import time
import tkinter as tk
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps, ImageTk

from theme_config import PET_THEMES, get_strips_dir, load_theme, save_theme

try:
    import websockets
except ImportError:
    websockets = None

try:
    import winsound
except ImportError:
    winsound = None

APP_DIR = Path(__file__).resolve().parent
STUDIO_PATH = APP_DIR / "toothless_studio.py"
API_URL = os.getenv("TOOTHLESS_API_URL", "http://127.0.0.1:8765")
WS_URL = API_URL.replace("http://", "ws://").replace("https://", "wss://").rstrip("/") + "/ws"

CHROMA_KEY = "#010203"

IDLE_SECONDS_TO_ROAM = 20
IDLE_SECONDS_TO_SLEEP = 90
SPRITE_SIZE = 96


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


def get_system_idle_seconds() -> float:
    """Return seconds since last keyboard or mouse input on Windows."""
    try:
        info = _LASTINPUTINFO()
        info.cbSize = ctypes.sizeof(_LASTINPUTINFO)
        if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
            millis = ctypes.windll.kernel32.GetTickCount() - info.dwTime
            return max(0.0, millis / 1000.0)
    except Exception:
        pass
    return 0.0


def _enable_hidpi() -> None:
    """Prevent Windows from blurry-upscaling Tkinter windows on 125%/150% displays."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def play_sfx(tones: list[tuple[int, int]], muted: bool) -> None:
    if muted or winsound is None:
        return

    def _run() -> None:
        for freq, ms in tones:
            try:
                winsound.Beep(max(37, min(32767, freq)), ms)
            except Exception:
                break

    threading.Thread(target=_run, daemon=True).start()


def _load_strip(
    strips_dir: Path,
    filename: str,
    frames: int,
    size: int = SPRITE_SIZE,
    flip: bool = False,
    trim_right_empty: bool = False,
) -> list[ImageTk.PhotoImage]:
    """Slice a horizontal 128px sprite strip into crisp chroma-keyed PhotoImages."""
    path = strips_dir / filename
    if not path.exists():
        return []
    sheet = Image.open(path).convert("RGBA")
    fw = sheet.width // frames
    fh = sheet.height
    out: list[ImageTk.PhotoImage] = []
    for i in range(frames):
        cell = sheet.crop((i * fw, 0, (i + 1) * fw, fh))
        if flip:
            cell = ImageOps.mirror(cell)
        if size != fw:
            cell = cell.resize((size, size), Image.Resampling.NEAREST)
        if trim_right_empty:
            # Keep only the right portion where peek_side dragon actually sits
            cell = cell.crop((int(size * 0.42), 0, size, size))
        arr = np.asarray(cell, dtype=np.uint8).copy()
        alpha = arr[:, :, 3]
        arr[alpha < 120, 3] = 0
        arr[alpha >= 120, 3] = 255
        clean = Image.fromarray(arr, mode="RGBA")
        canvas = Image.new("RGB", clean.size, (1, 2, 3))
        canvas.paste(clean, (0, 0), mask=clean.split()[3])
        out.append(ImageTk.PhotoImage(canvas))
    return out


class ToothlessPet:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title("Toothless")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.configure(bg=CHROMA_KEY)
        try:
            self.root.attributes("-transparentcolor", CHROMA_KEY)
        except Exception:
            pass

        self.sw = self.root.winfo_screenwidth()
        self.sh = self.root.winfo_screenheight()

        self.theme = load_theme()
        self.muted = False
        self.sleeping = False
        self.auto_sleeping = False
        self.mood = "peek"
        self.panel_open = False
        self.reply_visible = False
        self.roaming = False
        self.manual_roam = False
        self.returning = False

        # Anchor Y near lower-right edge
        self.home_y = max(120, self.sh - 240)
        self.roam_x = float(self.sw - SPRITE_SIZE - 20)
        self.roam_y = float(self.home_y)
        self.roam_dx = -4.5
        self.roam_dy = -1.5

        self._theme_strips: dict[str, dict[str, list[ImageTk.PhotoImage]]] = {}
        self._strips: dict[str, list[ImageTk.PhotoImage]] = self._get_strips(self.theme)
        self._last_interaction = time.monotonic()
        self._last_toast_msg = ""
        self._frame_idx = 0
        self._hide_after_id: str | None = None
        self._reply_after_id: str | None = None
        self._drag_y_offset = 0

        self._build_ui()
        self._snap_to_edge(peeking=True)
        self._animate_sprite()
        self._start_idle_watcher()
        self._start_ws_listener()

    def _pal(self) -> dict[str, str]:
        return PET_THEMES[self.theme]

    def _get_strips(self, theme: str) -> dict[str, list[ImageTk.PhotoImage]]:
        if theme in self._theme_strips:
            return self._theme_strips[theme]
        strips_dir = get_strips_dir(theme)
        # Mirror peek_side so Toothless peeks cleanly from the RIGHT screen border
        loaded: dict[str, list[ImageTk.PhotoImage]] = {
            "peek": _load_strip(strips_dir, "peek_side_128px_4f.png", 4, flip=True, trim_right_empty=True),
            "idle": _load_strip(strips_dir, "idle_128px_5f.png", 5),
            "happy": _load_strip(strips_dir, "happy_128px_4f.png", 4),
            "thinking": _load_strip(strips_dir, "thinking_128px_4f.png", 4),
            "hint": _load_strip(strips_dir, "silly_128px_5f.png", 5),
            "error": _load_strip(strips_dir, "angry_128px_4f.png", 4),
            "sad": _load_strip(strips_dir, "sad_128px_4f.png", 4),
            "sleep": _load_strip(strips_dir, "sleep_128px_5f.png", 5),
            "run_r": _load_strip(strips_dir, "run_128px_4f.png", 4, flip=False),
            "run_l": _load_strip(strips_dir, "run_128px_4f.png", 4, flip=True),
            "zoom_r": _load_strip(strips_dir, "zoomies_128px_4f.png", 4, flip=False),
            "zoom_l": _load_strip(strips_dir, "zoomies_128px_4f.png", 4, flip=True),
        }
        self._theme_strips[theme] = loaded
        return loaded

    def _build_ui(self) -> None:
        p = self._pal()
        self.wrapper = tk.Frame(self.root, bg=CHROMA_KEY)
        self.wrapper.pack(padx=2, pady=2)

        # Puffy Thought Cloud
        self.cloud_canvas = tk.Canvas(
            self.wrapper,
            width=260,
            height=110,
            bg=CHROMA_KEY,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self.cloud_canvas.bind("<Button-1>", lambda _e: self._hide_toast())

        # Compact hover prompt bar
        self.bar = tk.Frame(
            self.wrapper,
            bg=p["bg_panel"],
            highlightbackground=p["border"],
            highlightthickness=2,
            padx=6,
            pady=5,
        )

        self.entry = tk.Entry(
            self.bar,
            width=19,
            bg=p["bg_input"],
            fg=p["text_muted"],
            insertbackground=p["border"],
            relief="flat",
            font=("Segoe UI", 8),
        )
        self.entry.pack(side="left", ipady=3, padx=(0, 4))
        self.entry.insert(0, "Write order...")
        self.entry.bind("<FocusIn>", self._on_entry_focus_in)
        self.entry.bind("<FocusOut>", self._on_entry_focus_out)
        self.entry.bind("<Return>", self._on_send_order)

        self.mic_btn = self._make_btn("🎤", self._on_mic)
        self.mic_btn.pack(side="left", padx=1)

        self.app_btn = self._make_btn("⊞", self._open_studio)
        self.app_btn.pack(side="left", padx=1)

        self.theme_btn = self._make_btn("☀" if self.theme == "dark" else "☾", self._toggle_theme)
        self.theme_btn.pack(side="left", padx=1)

        self.mute_btn = self._make_btn("🔊", self._toggle_mute)
        self.mute_btn.pack(side="left", padx=1)

        self.close_btn = self._make_btn("✕", self.root.destroy)
        self.close_btn.pack(side="left", padx=(1, 0))

        # Sprite container anchored right so Toothless peeks cleanly from the edge
        self.sprite_box = tk.Frame(self.wrapper, bg=CHROMA_KEY)
        self.sprite_box.pack(side="bottom", anchor="e")
        self.sprite_label = tk.Label(self.sprite_box, bg=CHROMA_KEY, cursor="hand2", bd=0)
        self.sprite_label.pack(anchor="e")

        self.sprite_label.bind("<ButtonPress-1>", self._start_drag_y)
        self.sprite_label.bind("<B1-Motion>", self._on_drag_y)
        self.sprite_label.bind("<Double-Button-1>", lambda _e: self._open_studio())
        self.sprite_label.bind("<Button-3>", self._show_menu)

        for w in (
            self.wrapper,
            self.sprite_box,
            self.sprite_label,
            self.bar,
            self.entry,
            self.mic_btn,
            self.app_btn,
            self.theme_btn,
            self.mute_btn,
            self.close_btn,
        ):
            w.bind("<Enter>", self._on_enter)
            w.bind("<Leave>", self._on_leave)

        self.menu = tk.Menu(
            self.root,
            tearoff=0,
            bg=p["bg_panel"],
            fg=p["text_main"],
            activebackground=p["btn_hover"],
            activeforeground=p["btn_active_fg"],
        )
        self.menu.add_command(label="Open Toothless App", command=self._open_studio)
        self.menu.add_command(
            label="Switch to Light Fury Mode" if self.theme == "dark" else "Switch to Night Fury Mode",
            command=self._toggle_theme,
        )
        self._theme_menu_idx = self.menu.index("end")
        self.menu.add_command(label="Toggle Sleep", command=self._toggle_sleep)
        self.menu.add_command(label="Toggle Mute", command=self._toggle_mute)
        self.menu.add_separator()
        self.menu.add_command(label="Quit Toothless", command=self.root.destroy)

    def _make_btn(self, text: str, cmd: object) -> tk.Button:
        p = self._pal()
        return tk.Button(
            self.bar,
            text=text,
            command=cmd,  # type: ignore[arg-type]
            bg=p["btn_bg"],
            fg=p["text_main"],
            activebackground=p["btn_hover"],
            activeforeground=p["btn_active_fg"],
            relief="flat",
            bd=0,
            font=("Segoe UI", 8),
            padx=5,
            pady=2,
            cursor="hand2",
        )

    def _current_strip_key(self) -> str:
        if self.returning:
            return "zoom_r" if (self.sw - SPRITE_SIZE - 10) >= self.roam_x else "zoom_l"
        if self.roaming:
            return "run_r" if self.roam_dx >= 0 else "run_l"
        if self.sleeping:
            return "sleep"
        if self.mood in self._strips and self._strips[self.mood]:
            return self.mood
        return "idle"

    def _animate_sprite(self) -> None:
        key = self._current_strip_key()
        frames = self._strips.get(key) or self._strips.get("idle") or []
        if frames:
            self.sprite_label.configure(image=frames[self._frame_idx % len(frames)])
            self._frame_idx += 1

        if self.roaming or self.returning:
            delay_ms = 125
        elif self.sleeping:
            delay_ms = 1500  # Low-resource deep sleep mode
        elif self.mood == "peek" and not self.panel_open and not self.reply_visible:
            delay_ms = 420   # Gentle low-CPU edge peek
        else:
            delay_ms = 220
        self.root.after(delay_ms, self._animate_sprite)

    def _snap_to_edge(self, peeking: bool) -> None:
        if self.roaming or self.returning:
            return
        if peeking and not self.panel_open and not self.reply_visible:
            self.mood = "sleep" if self.sleeping else "peek"
            frames = self._strips.get(self.mood) or []
            if frames:
                self.sprite_label.configure(image=frames[0])
            self.root.update_idletasks()
            w = self.root.winfo_reqwidth()
            h = self.root.winfo_reqheight()
            x = self.sw - w
            y = min(self.sh - h - 10, max(10, self.home_y - h + SPRITE_SIZE))
            self.root.geometry(f"+{x}+{y}")
        else:
            if not self.sleeping and self.mood == "peek":
                self.mood = "idle"
            frames = self._strips.get(self.mood) or []
            if frames:
                self.sprite_label.configure(image=frames[0])
            self.root.update_idletasks()
            w = self.root.winfo_reqwidth()
            h = self.root.winfo_reqheight()
            x = self.sw - w - 10
            y = min(self.sh - h - 10, max(10, self.home_y - h + SPRITE_SIZE))
            self.root.geometry(f"+{x}+{y}")

    def _show_panel(self) -> None:
        self._last_interaction = time.monotonic()
        if self.auto_sleeping:
            self.auto_sleeping = False
            self.sleeping = False
        if self.roaming:
            self._begin_run_back()
            return
        if self.returning:
            return
        if self._hide_after_id:
            self.root.after_cancel(self._hide_after_id)
            self._hide_after_id = None
        if not self.panel_open:
            self.bar.pack(side="top", before=self.sprite_box, pady=(0, 3), anchor="e")
            self.panel_open = True
            self.mood = "idle"
            self._snap_to_edge(peeking=False)

    def _schedule_hide(self) -> None:
        if self._hide_after_id:
            self.root.after_cancel(self._hide_after_id)
        self._hide_after_id = self.root.after(700, self._maybe_hide_panel)

    def _maybe_hide_panel(self) -> None:
        self._hide_after_id = None
        if self.root.focus_get() is self.entry:
            return
        if self.panel_open:
            self.bar.pack_forget()
            self.panel_open = False
        if not self.reply_visible:
            self.mood = "peek"
            self._snap_to_edge(peeking=True)

    def _draw_thought_cloud(self, message: str) -> None:
        p = self._pal()
        c = self.cloud_canvas
        c.delete("all")
        tmp = c.create_text(130, 44, text=message, width=190, font=("Segoe UI", 8), justify="center", fill=p["text_main"])
        bbox = c.bbox(tmp)
        text_h = (bbox[3] - bbox[1]) if bbox else 32
        c.delete(tmp)

        box_h = max(56, min(148, text_h + 30))
        total_h = box_h + 28
        c.configure(width=260, height=total_h)
        x0, y0, x1, y1 = 20, 12, 240, 12 + box_h

        puffs = [
            (x0 - 8, y0 + 8, x0 + 34, y1 - 8),
            (x1 - 34, y0 + 8, x1 + 8, y1 - 8),
            (x0 + 16, y0 - 9, x0 + 86, y0 + 30),
            (x0 + 74, y0 - 11, x0 + 150, y0 + 30),
            (x0 + 138, y0 - 8, x1 - 14, y0 + 30),
            (x0 + 18, y1 - 26, x0 + 88, y1 + 8),
            (x0 + 76, y1 - 26, x0 + 152, y1 + 9),
            (x0 + 138, y1 - 26, x1 - 16, y1 + 8),
        ]
        for px0, py0, px1, py1 in puffs:
            c.create_oval(px0 - 2, py0 - 2, px1 + 2, py1 + 2, fill=p["border"], outline="")
        c.create_rectangle(x0 + 10, y0 + 8, x1 - 10, y1 - 8, fill=p["border"], outline="")
        for px0, py0, px1, py1 in puffs:
            c.create_oval(px0, py0, px1, py1, fill=p["bg_panel"], outline="")
        c.create_rectangle(x0 + 10, y0 + 8, x1 - 10, y1 - 8, fill=p["bg_panel"], outline="")

        c.create_oval(192, y1 + 5, 208, y1 + 19, fill=p["bg_panel"], outline=p["border"], width=2)
        c.create_oval(206, y1 + 19, 216, y1 + 28, fill=p["bg_panel"], outline=p["border"], width=2)

        c.create_text(x1 - 14, y0 + 8, text="×", fill=p["text_muted"], font=("Segoe UI", 9, "bold"))
        c.create_text(130, (y0 + y1) // 2 + 2, text=message, width=190, fill=p["text_main"], font=("Segoe UI", 8), justify="center")

    def _show_toast(self, message: str, mood: str = "happy", ms: int = 6000) -> None:
        self._last_interaction = time.monotonic()
        if mood != "sleep":
            self.auto_sleeping = False
            self.sleeping = False
        self.roaming = False
        self.returning = False
        self._last_toast_msg = message
        self.mood = mood if mood in self._strips else "happy"
        self._draw_thought_cloud(message)
        if not self.reply_visible:
            anchor = self.bar if self.panel_open else self.sprite_box
            self.cloud_canvas.pack(side="top", before=anchor, pady=(0, 2), anchor="e")
            self.reply_visible = True
        self._snap_to_edge(peeking=False)
        if self._reply_after_id:
            self.root.after_cancel(self._reply_after_id)
        self._reply_after_id = self.root.after(ms, self._hide_toast)

    def _hide_toast(self) -> None:
        self._reply_after_id = None
        if self.reply_visible:
            self.cloud_canvas.pack_forget()
            self.reply_visible = False
        if not self.panel_open:
            self.mood = "peek"
            self._snap_to_edge(peeking=True)

    # ---- 20s PC-idle roaming, 90s unused Toothless auto-sleep (wakes only on hover or /idle) ----
    def _start_idle_watcher(self) -> None:
        idle_s = get_system_idle_seconds()
        unused_s = time.monotonic() - self._last_interaction

        if self.sleeping:
            pass  # Stay asleep until user hovers over Toothless (or types /idle)
        elif unused_s >= IDLE_SECONDS_TO_SLEEP and not self.panel_open and not self.reply_visible:
            self.auto_sleeping = True
            self.sleeping = True
            if self.roaming:
                self._begin_run_back()
            elif not self.returning:
                self._snap_to_edge(peeking=True)
        elif not self.roaming and not self.returning:
            if idle_s >= IDLE_SECONDS_TO_ROAM and not self.panel_open and not self.reply_visible and not self.sleeping:
                self._start_roaming()
        elif self.roaming and not self.returning and not self.manual_roam:
            if idle_s < 1.0:
                self._begin_run_back()

        poll_ms = 1500 if self.sleeping else 500
        self.root.after(poll_ms, self._start_idle_watcher)

    def _start_roaming(self) -> None:
        self.roaming = True
        self.returning = False
        self.roam_x = float(self.sw - SPRITE_SIZE - 20)
        self.roam_y = float(max(80, min(self.sh - SPRITE_SIZE - 80, self.home_y)))
        self.roam_dx = -4.5
        self.roam_dy = -1.4
        self._tick_roam()

    def _begin_run_back(self) -> None:
        """Toothless runs smoothly back to the right border instead of teleporting!"""
        if not self.roaming:
            return
        self.roaming = False
        self.manual_roam = False
        self.returning = True
        self._tick_return()

    def _tick_roam(self) -> None:
        if not self.roaming:
            return
        self.roam_x += self.roam_dx
        self.roam_y += self.roam_dy
        if self.roam_x <= 24:
            self.roam_dx = abs(self.roam_dx)
        elif self.roam_x >= self.sw - SPRITE_SIZE - 24:
            self.roam_dx = -abs(self.roam_dx)
        if self.roam_y <= 40:
            self.roam_dy = abs(self.roam_dy)
        elif self.roam_y >= self.sh - SPRITE_SIZE - 75:
            self.roam_dy = -abs(self.roam_dy)

        self.root.geometry(f"+{int(self.roam_x)}+{int(self.roam_y)}")
        self.root.after(33, self._tick_roam)

    def _tick_return(self) -> None:
        if not self.returning:
            return
        target_x = float(self.sw - SPRITE_SIZE)
        target_y = float(max(10, min(self.sh - SPRITE_SIZE - 10, self.home_y)))
        dx = target_x - self.roam_x
        dy = target_y - self.roam_y
        dist = (dx * dx + dy * dy) ** 0.5
        speed = 16.0  # Brisk scamper back to the edge!

        if dist <= speed:
            self.returning = False
            self.mood = "peek"
            self._snap_to_edge(peeking=not self.panel_open and not self.reply_visible)
            return

        self.roam_x += (dx / dist) * speed
        self.roam_y += (dy / dist) * speed
        self.root.geometry(f"+{int(self.roam_x)}+{int(self.roam_y)}")
        self.root.after(25, self._tick_return)

    # ---- Events ----
    def _on_enter(self, _e: tk.Event) -> None:
        self._show_panel()

    def _on_leave(self, _e: tk.Event) -> None:
        self._schedule_hide()

    def _on_entry_focus_in(self, _e: tk.Event) -> None:
        if self.entry.get() == "Write order...":
            self.entry.delete(0, "end")
            self.entry.configure(fg=self._pal()["text_main"])

    def _on_entry_focus_out(self, _e: tk.Event) -> None:
        if not self.entry.get().strip():
            self.entry.insert(0, "Write order...")
            self.entry.configure(fg=self._pal()["text_muted"])
        self._schedule_hide()

    def _handle_slash_command(self, cmd: str) -> bool:
        """Handle local /commands with zero LLM tokens. Returns True if handled."""
        c = cmd.lower().split()[0]
        if c == "/sleep":
            self.roaming = False
            self.returning = False
            self.auto_sleeping = False
            self.sleeping = True
            self.mood = "sleep"
            if self.panel_open:
                self.bar.pack_forget()
                self.panel_open = False
            self._show_toast("Zzz... going to sleep.", mood="sleep", ms=2500)
            return True
        if c in ("/idle", "/wake"):
            self.roaming = False
            self.returning = False
            self.auto_sleeping = False
            self.sleeping = False
            self.mood = "idle"
            self._show_toast("Awake and ready!", mood="happy", ms=2600)
            return True
        if c in ("/roam", "/walk"):
            self.sleeping = False
            self.auto_sleeping = False
            self.manual_roam = True
            if self.panel_open:
                self.bar.pack_forget()
                self.panel_open = False
            if self.reply_visible:
                self._hide_toast()
            self._start_roaming()
            return True
        if c == "/mute":
            self.muted = True
            self.mute_btn.configure(text="🔇")
            self._show_toast("Sound effects muted.", mood="idle", ms=2200)
            return True
        if c == "/unmute":
            self.muted = False
            self.mute_btn.configure(text="🔊")
            play_sfx([(460, 65), (620, 80)], self.muted)
            self._show_toast("Sound effects ON!", mood="happy", ms=2200)
            return True
        if c == "/app":
            self._open_studio()
            return True
        if c == "/help":
            self._show_toast(
                "Commands:\n/sleep  /idle  /roam\n/mute  /unmute  /app",
                mood="hint",
                ms=5500,
            )
            return True
        return False

    def _on_send_order(self, _e: tk.Event | None = None) -> None:
        order = self.entry.get().strip()
        if not order or order == "Write order...":
            return
        self.entry.delete(0, "end")
        self.root.focus_set()
        if order.startswith("/") and self._handle_slash_command(order):
            return
        play_sfx([(220, 60), (310, 80)], self.muted)
        self._show_toast("Thinking...", mood="thinking", ms=12000)
        threading.Thread(target=self._send_to_backend, args=(order,), daemon=True).start()

    def _send_to_backend(self, order: str) -> None:
        try:
            payload = json.dumps({
                "message": order,
                "history": [],
                "session_id": "pet",
            }).encode("utf-8")
            req = urllib.request.Request(
                f"{API_URL}/chat",
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=45) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                reply = data.get("result", {}).get("reply", "Done!")
                mood = data.get("result", {}).get("mood", "happy")
                if mood not in self._strips:
                    mood = "happy"
                self.root.after(0, lambda: self._show_toast(reply, mood=mood, ms=8500))
        except Exception as exc:
            self.root.after(0, lambda: self._show_toast(f"Oops: {exc}", mood="error", ms=5000))

    def _fill_entry_from_voice(self, transcript: str) -> None:
        self._show_panel()
        self.entry.delete(0, "end")
        self.entry.insert(0, transcript)
        self.entry.configure(fg=self._pal()["text_main"])
        self.entry.focus_set()
        self.entry.icursor("end")
        self._show_toast("Voice captured! Press Enter to send.", mood="happy", ms=4000)

    def _on_mic(self) -> None:
        play_sfx([(460, 65), (600, 80)], self.muted)
        self._show_toast("Listening (5s)... speak your prompt!", mood="hint", ms=6000)

        def _worker() -> None:
            try:
                from mic_listener import record_to_prompt
                ok, msg = record_to_prompt(duration=5.0)
                if ok:
                    self.root.after(0, lambda m=msg: self._fill_entry_from_voice(m))
                else:
                    self.root.after(0, lambda m=msg: self._show_toast(m, mood="hint", ms=5000))
            except Exception as exc:
                self.root.after(0, lambda e=exc: self._show_toast(f"Mic error: {e}", mood="error", ms=5000))

        threading.Thread(target=_worker, daemon=True).start()

    def _open_studio(self) -> None:
        play_sfx([(380, 60), (540, 85)], self.muted)
        if STUDIO_PATH.exists():
            subprocess.Popen([sys.executable.replace("python.exe", "pythonw.exe"), str(STUDIO_PATH)])

    def _toggle_theme(self) -> None:
        self.theme = "light" if self.theme == "dark" else "dark"
        save_theme(self.theme)
        self._apply_theme()

    def _apply_theme(self) -> None:
        p = self._pal()
        self._strips = self._get_strips(self.theme)

        self.bar.configure(bg=p["bg_panel"], highlightbackground=p["border"])
        is_placeholder = self.entry.get() == "Write order..."
        self.entry.configure(
            bg=p["bg_input"],
            fg=p["text_muted"] if is_placeholder else p["text_main"],
            insertbackground=p["border"],
        )

        self.theme_btn.configure(text="☀" if self.theme == "dark" else "☾")
        for btn in (self.mic_btn, self.app_btn, self.theme_btn, self.mute_btn, self.close_btn):
            btn.configure(
                bg=p["btn_bg"],
                fg=p["text_main"],
                activebackground=p["btn_hover"],
                activeforeground=p["btn_active_fg"],
            )

        self.menu.configure(
            bg=p["bg_panel"],
            fg=p["text_main"],
            activebackground=p["btn_hover"],
            activeforeground=p["btn_active_fg"],
        )
        self.menu.entryconfigure(
            self._theme_menu_idx,
            label="Switch to Light Fury Mode" if self.theme == "dark" else "Switch to Night Fury Mode",
        )

        if self.reply_visible and self._last_toast_msg:
            self._draw_thought_cloud(self._last_toast_msg)

        frames = self._strips.get(self._current_strip_key()) or self._strips.get("idle") or []
        if frames:
            self.sprite_label.configure(image=frames[self._frame_idx % len(frames)])

    def _toggle_mute(self) -> None:
        self.muted = not self.muted
        self.mute_btn.configure(text="🔇" if self.muted else "🔊")

    def _toggle_sleep(self) -> None:
        self.sleeping = not self.sleeping
        self._snap_to_edge(peeking=True)

    def _show_menu(self, event: tk.Event) -> None:
        self.menu.tk_popup(event.x_root, event.y_root)

    def _start_drag_y(self, event: tk.Event) -> None:
        self._drag_y_offset = event.y_root - self.home_y

    def _on_drag_y(self, event: tk.Event) -> None:
        self.home_y = max(80, min(self.sh - 110, event.y_root - self._drag_y_offset))
        self._snap_to_edge(peeking=not self.panel_open and not self.reply_visible)

    def _start_ws_listener(self) -> None:
        if websockets is None:
            return
        threading.Thread(target=lambda: asyncio.run(self._ws_loop()), daemon=True).start()

    async def _ws_loop(self) -> None:
        while True:
            try:
                async with websockets.connect(WS_URL) as ws:  # type: ignore[union-attr]
                    async for raw in ws:
                        try:
                            event = json.loads(raw)
                        except Exception:
                            continue
                        etype = event.get("type")
                        if etype == "state":
                            msg = str(event.get("message") or "")
                            mood = str(event.get("mood") or "thinking")
                            if msg:
                                self.root.after(0, lambda m=msg, md=mood: self._show_toast(m, mood=md, ms=9000))
                        elif etype == "feedback":
                            result = event.get("result") or {}
                            tokens = event.get("tokens") or {}
                            reply = str(result.get("reply") or "Done!")
                            mood = str(result.get("mood") or "happy")
                            tok = int(tokens.get("total_tokens", 0) or 0)
                            if tok > 0:
                                reply = f"{reply}\n(⚡ {tok} tokens)"
                            tones = [(520, 65), (720, 90)] if mood == "happy" else [(380, 70), (490, 85)]
                            self.root.after(0, lambda r=reply, md=mood, t=tones: (play_sfx(t, self.muted), self._show_toast(r, mood=md, ms=9000)))
                        elif etype == "stats":
                            msg = str(event.get("message") or "")
                            if msg:
                                self.root.after(0, lambda m=msg: self._show_toast(m, mood="hint", ms=6000))
            except Exception:
                await asyncio.sleep(4)

    def run(self) -> None:
        self.root.mainloop()


if __name__ == "__main__":
    _enable_hidpi()
    ToothlessPet().run()
