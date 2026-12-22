"""Toothless Studio — Full HTTYD Night Fury Arcade AI App (Step 2).

Modern AI desktop app layout (sidebar + chat + composer with prompt & mic)
with an animated Toothless walking along the top rim of the chat box!
Uses built-in Tkinter + Pillow + SQLite + winsound (zero extra installs).
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import threading
import tkinter as tk
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageOps, ImageTk

from theme_config import STUDIO_THEMES, get_strips_dir, load_theme, save_theme

try:
    import winsound
except ImportError:
    winsound = None

APP_DIR = Path(__file__).resolve().parent
DB_PATH = APP_DIR.parent / "backend" / "toothless.db"
API_URL = os.getenv("TOOTHLESS_API_URL", "http://127.0.0.1:8765")


def load_stats() -> tuple[int, int, int, int]:
    """Return (xp, streak_days, today_tokens, daily_budget)."""
    if not DB_PATH.exists():
        return (0, 1, 0, 100_000)
    try:
        with sqlite3.connect(DB_PATH) as conn:
            row = conn.execute("SELECT xp, streak_days FROM study_stats WHERE id = 1").fetchone()
            xp, streak = (int(row[0]), int(row[1])) if row else (0, 1)
            tok = conn.execute(
                "SELECT COALESCE(SUM(total_tokens), 0) FROM token_logs WHERE day = date('now')"
            ).fetchone()
            return (xp, streak, int(tok[0]) if tok else 0, 100_000)
    except Exception:
        return (0, 1, 0, 100_000)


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


class ToothlessStudioApp:
    def __init__(self) -> None:
        self.theme = load_theme()
        p = self._pal()
        self.root = tk.Tk()
        self.root.title(p["window_title"])
        self.root.geometry("1040x680")
        self.root.minsize(820, 540)
        self.root.configure(bg=p["bg_root"])
        icon_path = APP_DIR / "assets" / "toothless.ico"
        if icon_path.exists():
            try:
                self.root.iconbitmap(str(icon_path))
            except Exception:
                pass

        self.muted = False
        self._voice_recorder = None
        self.selected_lang = tk.StringVar(value="python")
        self.selected_mode = tk.StringVar(value="chat")
        self._model_aliases = {
            "Toothless Brain": "freellmapi:auto:toothless",
        }
        self._id_to_alias = {v: k for k, v in self._model_aliases.items()}
        self.selected_model = tk.StringVar(value="Toothless Brain")
        self.available_models = [
            "Toothless Brain",
            "freellmapi:auto",
            "ollama:qwen2.5-coder:3b",
            "gemini-3.8-flash",
            "gemini-4-helium",
            "gemini-4-carbon",
            "gemini-4-hydrogen",
            "gemini-4-neon",
            "gemini-4-argon",
            "gemini-2.5-pro",
        ]
        self.sessions: list[dict[str, object]] = [
            {"title": "New Study Flight", "messages": []}
        ]
        self.current_session = 0

        # Walker animation state (Toothless patrolling along the chat box rim)
        self._theme_sprites: dict[str, dict[str, object]] = {}
        self._walk_sprites_r: list[ImageTk.PhotoImage] = []
        self._walk_sprites_l: list[ImageTk.PhotoImage] = []
        self._mood_sprites: dict[str, ImageTk.PhotoImage] = {}
        self._walker_x = 80
        self._walker_dir = 1
        self._walker_frame = 0
        self._walker_paused_ticks = 0
        self._walker_mood = "walk"  # walk | thinking | happy | hint | sleep
        self._walker_item: int | None = None
        self._walker_line_item: int | None = None
        self._bubble_text_item: int | None = None
        self._canvas_width = 760

        self._load_sprites_for_theme(self.theme)
        self._build_layout()
        self._refresh_stats()
        threading.Thread(target=self._fetch_models, daemon=True).start()
        self._load_saved_history()
        self._animate_walker()

    def _pal(self) -> dict[str, str]:
        return STUDIO_THEMES[self.theme]

    def _load_sprites_for_theme(self, theme: str) -> None:
        if theme in self._theme_sprites:
            cached = self._theme_sprites[theme]
            self._walk_sprites_r = cached["walk_r"]  # type: ignore[assignment]
            self._walk_sprites_l = cached["walk_l"]  # type: ignore[assignment]
            self._mood_sprites = cached["moods"]  # type: ignore[assignment]
            return

        strips_dir = get_strips_dir(theme)

        def _load_strip_frames(filename: str, count: int, size: int = 72, flip: bool = False) -> list[ImageTk.PhotoImage]:
            path = strips_dir / filename
            if not path.exists():
                return []
            sheet = Image.open(path).convert("RGBA")
            fw = sheet.width // count
            fh = sheet.height
            frames: list[ImageTk.PhotoImage] = []
            for i in range(count):
                cell = sheet.crop((i * fw, 0, (i + 1) * fw, fh))
                if flip:
                    cell = ImageOps.mirror(cell)
                cell = cell.resize((size, size), Image.Resampling.NEAREST)
                frames.append(ImageTk.PhotoImage(cell))
            return frames

        walk_r = _load_strip_frames("run_128px_4f.png", 4, size=72, flip=False)
        walk_l = _load_strip_frames("run_128px_4f.png", 4, size=72, flip=True)
        moods: dict[str, ImageTk.PhotoImage] = {}

        for mood, fname, count in (
            ("idle", "idle_128px_5f.png", 5),
            ("thinking", "thinking_128px_4f.png", 4),
            ("happy", "happy_128px_4f.png", 4),
            ("hint", "silly_128px_5f.png", 5),
            ("error", "angry_128px_4f.png", 4),
            ("sleep", "sleep_128px_5f.png", 5),
        ):
            frames = _load_strip_frames(fname, count, size=72)
            if frames:
                moods[mood] = frames[0]

        if not walk_r and "idle" in moods:
            walk_r.append(moods["idle"])
            walk_l.append(moods["idle"])

        self._theme_sprites[theme] = {
            "walk_r": walk_r,
            "walk_l": walk_l,
            "moods": moods,
        }
        self._walk_sprites_r = walk_r
        self._walk_sprites_l = walk_l
        self._mood_sprites = moods

    def _build_layout(self) -> None:
        p = self._pal()
        # Left Sidebar (AI app history + HUD)
        self.sidebar = tk.Frame(self.root, bg=p["bg_sidebar"], width=230, highlightbackground=p["border"], highlightthickness=1)
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)

        self.brand = tk.Frame(self.sidebar, bg=p["bg_sidebar"], padx=14, pady=14)
        self.brand.pack(fill="x")
        self.brand_title = tk.Label(
            self.brand,
            text="TOOTHLESS",
            bg=p["bg_sidebar"],
            fg=p["plasma"],
            font=("Consolas", 14, "bold"),
        )
        self.brand_title.pack(anchor="w")
        self.brand_sub = tk.Label(
            self.brand,
            text=p["subtitle"],
            bg=p["bg_sidebar"],
            fg=p["text_dim"],
            font=("Consolas", 7, "bold"),
        )
        self.brand_sub.pack(anchor="w")

        self.new_btn = tk.Button(
            self.sidebar,
            text="+  NEW FLIGHT",
            command=self._new_session,
            bg=p["btn_new_bg"],
            fg=p["text"],
            activebackground=p["plasma"],
            activeforeground=p["dark"],
            relief="flat",
            font=("Consolas", 9, "bold"),
            pady=8,
            cursor="hand2",
            highlightbackground=p["plasma"],
            highlightthickness=1,
        )
        self.new_btn.pack(fill="x", padx=14, pady=(0, 6))

        self.clear_btn = tk.Button(
            self.sidebar,
            text="🗑  DELETE CHAT",
            command=self._delete_current_chat,
            bg=p["btn_del_bg"],
            fg=p["btn_del_fg"],
            activebackground=p["btn_del_active"],
            activeforeground=p["dark"],
            relief="flat",
            font=("Consolas", 8, "bold"),
            pady=6,
            cursor="hand2",
            highlightbackground=p["btn_del_border"],
            highlightthickness=1,
        )
        self.clear_btn.pack(fill="x", padx=14, pady=(0, 12))

        self.recent_lbl = tk.Label(
            self.sidebar,
            text="RECENT FLIGHTS",
            bg=p["bg_sidebar"],
            fg=p["text_dim"],
            font=("Consolas", 7, "bold"),
            padx=14,
        )
        self.recent_lbl.pack(anchor="w")

        self.history_list = tk.Frame(self.sidebar, bg=p["bg_sidebar"], padx=10, pady=6)
        self.history_list.pack(fill="both", expand=True)
        self._render_history()

        # Model Dropdown Card (right above HUD)
        self.model_card = tk.Frame(
            self.sidebar, bg=p["bg_card"], highlightbackground=p["plasma"], highlightthickness=1, padx=10, pady=8
        )
        self.model_card.pack(fill="x", padx=10, pady=(0, 8))
        self.model_lbl = tk.Label(
            self.model_card,
            text="DRAGON BRAIN (MODEL)",
            bg=p["bg_card"],
            fg=p["plasma_soft"],
            font=("Consolas", 7, "bold"),
        )
        self.model_lbl.pack(anchor="w", pady=(0, 4))

        self.model_menu = tk.OptionMenu(
            self.model_card,
            self.selected_model,
            *self.available_models,
            command=self._on_model_change,
        )
        self.model_menu.configure(
            bg=p["bg_sidebar"],
            fg=p["text"],
            activebackground=p["plasma"],
            activeforeground=p["dark"],
            highlightthickness=1,
            highlightbackground=p["border"],
            relief="flat",
            font=("Consolas", 8, "bold"),
            anchor="w",
        )
        self.model_menu["menu"].configure(
            bg=p["bg_sidebar"],
            fg=p["text"],
            activebackground=p["plasma"],
            activeforeground=p["dark"],
            font=("Consolas", 8),
        )
        self.model_menu.pack(fill="x")

        # Bottom HUD card in sidebar (XP + Streak + Token Meter + Theme + SFX)
        self.hud = tk.Frame(self.sidebar, bg=p["bg_card"], highlightbackground=p["border"], highlightthickness=1, padx=12, pady=10)
        self.hud.pack(fill="x", padx=10, pady=10)

        self.hud_xp = tk.Label(self.hud, text="★ 0 XP  •  1D", bg=p["bg_card"], fg=p["gold"], font=("Consolas", 9, "bold"))
        self.hud_xp.pack(anchor="w")

        self.hud_tokens = tk.Label(
            self.hud,
            text="TOKENS: 0 / 100,000",
            bg=p["bg_card"],
            fg=p["plasma_soft"],
            font=("Consolas", 7, "bold"),
        )
        self.hud_tokens.pack(anchor="w", pady=(6, 3))

        self.token_bar_canvas = tk.Canvas(self.hud, height=8, bg=p["bg_root"], highlightthickness=1, highlightbackground=p["border"])
        self.token_bar_canvas.pack(fill="x")
        self.token_bar_fill = self.token_bar_canvas.create_rectangle(0, 0, 6, 8, fill=p["plasma"], width=0)

        self.theme_btn = tk.Button(
            self.hud,
            text="☀  LIGHT FURY" if self.theme == "dark" else "☾  NIGHT FURY",
            command=self._toggle_theme,
            bg=p["bg_sidebar"],
            fg=p["plasma"],
            activebackground=p["plasma"],
            activeforeground=p["dark"],
            relief="flat",
            font=("Consolas", 8, "bold"),
            pady=4,
            cursor="hand2",
        )
        self.theme_btn.pack(fill="x", pady=(8, 0))

        self.mute_btn = tk.Button(
            self.hud,
            text="🔊  SFX ON",
            command=self._toggle_mute,
            bg=p["bg_sidebar"],
            fg=p["text_dim"],
            activebackground=p["plasma"],
            activeforeground=p["dark"],
            relief="flat",
            font=("Consolas", 8, "bold"),
            pady=4,
            cursor="hand2",
        )
        self.mute_btn.pack(fill="x", pady=(4, 0))

        # Main Area
        self.main = tk.Frame(self.root, bg=p["bg_root"])
        self.main.pack(side="left", fill="both", expand=True)

        # Top Control Bar (Language + Study Mode pills)
        self.topbar = tk.Frame(self.main, bg=p["bg_sidebar"], height=48, highlightbackground=p["border"], highlightthickness=1)
        self.topbar.pack(fill="x")
        self.topbar.pack_propagate(False)

        self.lang_wrap = tk.Frame(self.topbar, bg=p["bg_sidebar"])
        self.lang_wrap.pack(side="left", padx=14, pady=9)
        self.lang_lbl = tk.Label(self.lang_wrap, text="LANG:", bg=p["bg_sidebar"], fg=p["text_dim"], font=("Consolas", 8, "bold"))
        self.lang_lbl.pack(side="left", padx=(0, 6))
        self._lang_btns: dict[str, tk.Button] = {}
        for code, label in (("cpp", "C++"), ("python", "Python"), ("html", "HTML"), ("javascript", "JS")):
            b = tk.Button(
                self.lang_wrap,
                text=label,
                command=lambda c=code: self._set_lang(c),
                relief="flat",
                font=("Consolas", 8, "bold"),
                padx=9,
                pady=3,
                cursor="hand2",
            )
            b.pack(side="left", padx=2)
            self._lang_btns[code] = b

        self.mode_wrap = tk.Frame(self.topbar, bg=p["bg_sidebar"])
        self.mode_wrap.pack(side="right", padx=14, pady=9)
        self.mode_lbl = tk.Label(self.mode_wrap, text="MODE:", bg=p["bg_sidebar"], fg=p["text_dim"], font=("Consolas", 8, "bold"))
        self.mode_lbl.pack(side="left", padx=(0, 6))
        self._mode_btns: dict[str, tk.Button] = {}
        for code, label in (("chat", "Chat"), ("check", "Check"), ("hint", "Hint"), ("explain", "Explain"), ("quiz", "Quiz")):
            b = tk.Button(
                self.mode_wrap,
                text=label,
                command=lambda c=code: self._set_mode(c),
                relief="flat",
                font=("Consolas", 8, "bold"),
                padx=9,
                pady=3,
                cursor="hand2",
            )
            b.pack(side="left", padx=2)
            self._mode_btns[code] = b

        self._style_pills()

        # Chat Scroll Area (with subtle arcade card border)
        self.chat_outer = tk.Frame(self.main, bg=p["bg_chat"], highlightbackground=p["plasma"], highlightthickness=1)
        self.chat_outer.pack(fill="both", expand=True, padx=14, pady=(12, 0))

        self.chat_canvas = tk.Canvas(self.chat_outer, bg=p["bg_chat"], highlightthickness=0, bd=0)
        scrollbar = tk.Scrollbar(self.chat_outer, orient="vertical", command=self.chat_canvas.yview)
        self.chat_inner = tk.Frame(self.chat_canvas, bg=p["bg_chat"])

        self.chat_inner.bind(
            "<Configure>",
            lambda _e: self.chat_canvas.configure(scrollregion=self.chat_canvas.bbox("all")),
        )
        self._chat_window = self.chat_canvas.create_window((0, 0), window=self.chat_inner, anchor="nw")
        self.chat_canvas.bind(
            "<Configure>",
            lambda e: self.chat_canvas.itemconfigure(self._chat_window, width=e.width),
        )
        self.chat_canvas.configure(yscrollcommand=scrollbar.set)
        self.chat_canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.chat_canvas.bind_all(
            "<MouseWheel>",
            lambda e: self.chat_canvas.yview_scroll(int(-1 * (e.delta / 120)), "units"),
        )

        # Animated Toothless Stage — walks right across the TOP of the prompt/composer box!
        self.walk_canvas = tk.Canvas(self.main, height=74, bg=p["bg_root"], highlightthickness=0, bd=0)
        self.walk_canvas.pack(fill="x", padx=14, pady=(2, 0))
        self.walk_canvas.bind("<Configure>", lambda e: setattr(self, "_canvas_width", max(200, e.width)))
        self._walker_line_item = self.walk_canvas.create_line(0, 72, 2000, 72, fill=p["plasma"], width=2)

        if self._walk_sprites_r:
            self._walker_item = self.walk_canvas.create_image(
                self._walker_x, 40, image=self._walk_sprites_r[0]
            )
        self._bubble_text_item = self.walk_canvas.create_text(
            self._walker_x,
            12,
            text="",
            fill=p["plasma_soft"],
            font=("Consolas", 8, "bold"),
        )

        # Bottom Composer (Prompt box + Mic + Send)
        self.composer = tk.Frame(self.main, bg=p["bg_card"], highlightbackground=p["plasma"], highlightthickness=2, padx=10, pady=8)
        self.composer.pack(fill="x", padx=14, pady=(0, 12))

        self.input_box = tk.Text(
            self.composer,
            height=3,
            bg=p["bg_input"],
            fg=p["text"],
            insertbackground=p["plasma"],
            relief="flat",
            font=("Segoe UI", 10),
            wrap="word",
            padx=8,
            pady=6,
        )
        self.input_box.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.input_box.bind("<Return>", self._on_enter_send)

        self.btns = tk.Frame(self.composer, bg=p["bg_card"])
        self.btns.pack(side="right", fill="y")

        self.mic_btn = tk.Button(
            self.btns,
            text="🎤 MIC",
            command=self._on_mic,
            bg=p["mic_bg"],
            fg=p["text"],
            activebackground=p["plasma"],
            activeforeground=p["dark"],
            relief="flat",
            font=("Consolas", 8, "bold"),
            padx=10,
            pady=4,
            cursor="hand2",
        )
        self.mic_btn.pack(fill="x", pady=(0, 4))

        self.files_btn = tk.Button(
            self.btns,
            text="📁 FILES",
            command=self._open_file_navigator,
            bg=p["mic_bg"],
            fg=p["text"],
            activebackground=p["plasma"],
            activeforeground=p["dark"],
            relief="flat",
            font=("Consolas", 8, "bold"),
            padx=10,
            pady=4,
            cursor="hand2",
        )
        self.files_btn.pack(fill="x", pady=(0, 4))

        self.send_btn = tk.Button(
            self.btns,
            text="SEND ▶",
            command=self._on_send,
            bg=p["plasma"],
            fg=p["dark"],
            activebackground=p["plasma_soft"],
            activeforeground=p["dark"],
            relief="flat",
            font=("Consolas", 9, "bold"),
            padx=12,
            pady=5,
            cursor="hand2",
        )
        self.send_btn.pack(fill="x")

    def _style_pills(self) -> None:
        p = self._pal()
        for code, b in self._lang_btns.items():
            active = code == self.selected_lang.get()
            b.configure(bg=p["plasma"] if active else p["pill_idle_bg"], fg=p["dark"] if active else p["text_dim"])
        for code, b in self._mode_btns.items():
            active = code == self.selected_mode.get()
            b.configure(bg=p["gold"] if active else p["pill_idle_bg"], fg=p["dark"] if active else p["text_dim"])

    def _set_lang(self, code: str) -> None:
        self.selected_lang.set(code)
        self._style_pills()
        self._set_walker_status(f"{code.upper()} ready!", "happy", ticks=14)

    def _set_mode(self, code: str) -> None:
        self.selected_mode.set(code)
        self._style_pills()
        self._set_walker_status(f"Mode: {code.upper()}", "hint", ticks=14)

    def _render_history(self) -> None:
        p = self._pal()
        for child in self.history_list.winfo_children():
            child.destroy()
        for idx, s in enumerate(self.sessions):
            active = idx == self.current_session
            row_bg = p["hist_active_bg"] if active else p["bg_sidebar"]
            row = tk.Frame(self.history_list, bg=row_bg)
            row.pack(fill="x", pady=2)
            btn = tk.Button(
                row,
                text=f"▸  {s['title']}",
                command=lambda i=idx: self._switch_session(i),
                bg=row_bg,
                fg=p["plasma_soft"] if active else p["text_dim"],
                activebackground=p["hist_hover_bg"],
                activeforeground=p["text"],
                relief="flat",
                anchor="w",
                font=("Segoe UI", 9),
                padx=8,
                pady=6,
                cursor="hand2",
            )
            btn.pack(side="left", fill="x", expand=True)

            del_btn = tk.Button(
                row,
                text="×",
                command=lambda i=idx: self._delete_session(i),
                bg=row_bg,
                fg=p["text_dim"],
                activebackground=p["btn_del_active"],
                activeforeground=p["dark"],
                relief="flat",
                font=("Segoe UI", 9, "bold"),
                padx=6,
                pady=4,
                cursor="hand2",
            )
            del_btn.pack(side="right")

    def _clear_saved_db_history(self) -> None:
        try:
            req = urllib.request.Request(f"{API_URL}/history", method="DELETE")
            urllib.request.urlopen(req, timeout=3)
        except Exception:
            if DB_PATH.exists():
                try:
                    with sqlite3.connect(DB_PATH) as conn:
                        conn.execute("DELETE FROM chat_messages")
                        conn.commit()
                except Exception:
                    pass

    def _delete_session(self, idx: int) -> None:
        if idx == 0:
            self._clear_saved_db_history()
        if len(self.sessions) <= 1:
            self.sessions = [{"title": "New Study Flight", "messages": []}]
            self.current_session = 0
        else:
            self.sessions.pop(idx)
            if self.current_session >= len(self.sessions):
                self.current_session = len(self.sessions) - 1
        self._render_history()
        self._reload_chat_messages()
        self._set_walker_status("Chat cleared!", "happy", ticks=14)

    def _delete_current_chat(self) -> None:
        self._delete_session(self.current_session)

    def _new_session(self) -> None:
        num = len(self.sessions) + 1
        self.sessions.append({"title": f"Flight #{num}", "messages": []})
        self.current_session = len(self.sessions) - 1
        self._render_history()
        self._reload_chat_messages()
        self._set_walker_status("Fresh flight!", "happy", ticks=16)

    def _switch_session(self, idx: int) -> None:
        self.current_session = idx
        self._render_history()
        self._reload_chat_messages()

    def _reload_chat_messages(self) -> None:
        for child in self.chat_inner.winfo_children():
            child.destroy()
        msgs = self.sessions[self.current_session]["messages"]
        assert isinstance(msgs, list)
        for m in msgs:
            self._render_bubble(m["role"], m["text"], m.get("tokens", 0), m.get("model", ""))

    def _add_message(self, role: str, text: str, tokens: int = 0, model: str = "") -> None:
        msgs = self.sessions[self.current_session]["messages"]
        assert isinstance(msgs, list)
        msgs.append({"role": role, "text": text, "tokens": tokens, "model": model})
        if role == "user" and len(msgs) <= 2:
            title = text.strip().replace("\n", " ")[:22]
            self.sessions[self.current_session]["title"] = title or "Study Flight"
            self._render_history()
        self._render_bubble(role, text, tokens, model)

    def _render_bubble(self, role: str, text: str, tokens: int = 0, model: str = "") -> None:
        p = self._pal()
        is_user = role == "user"
        row = tk.Frame(self.chat_inner, bg=p["bg_chat"], padx=14, pady=6)
        row.pack(fill="x")

        card_bg = p["bg_user"] if is_user else p["bg_bot"]
        card = tk.Frame(
            row,
            bg=card_bg,
            highlightbackground=p["border"] if is_user else p["plasma"],
            highlightthickness=1,
            padx=12,
            pady=9,
        )
        card.pack(side="right" if is_user else "left", anchor="e" if is_user else "w")

        stamp = datetime.now().strftime("%H:%M")
        meta = f"YOU  •  {stamp}" if is_user else f"TOOTHLESS  •  {stamp}"
        if model and not is_user:
            meta += f"  •  {model}"
        if tokens > 0:
            meta += f"  •  ⚡ {tokens} tokens"
        tk.Label(
            card,
            text=meta,
            bg=card_bg,
            fg=p["gold"] if is_user else p["plasma_soft"],
            font=("Consolas", 7, "bold"),
        ).pack(anchor="w", pady=(0, 3))

        tk.Label(
            card,
            text=text,
            bg=card_bg,
            fg=p["text"],
            font=("Segoe UI", 10),
            justify="left",
            wraplength=580,
        ).pack(anchor="w")

        self.root.after(40, lambda: self.chat_canvas.yview_moveto(1.0))

    def _on_enter_send(self, event: tk.Event) -> str | None:
        if event.state & 0x0001:  # Shift+Enter inserts newline
            return None
        self._on_send()
        return "break"

    def _handle_slash_command(self, cmd: str) -> bool:
        c = cmd.lower().split()[0]
        if c == "/sleep":
            self._set_walker_status("Zzz... sleeping", "sleep", ticks=60)
            self._add_message("toothless", "Zzz... curled up for a nap. Type /idle to wake me up!")
            return True
        if c in ("/idle", "/wake"):
            self._set_walker_status("Awake!", "happy", ticks=16)
            self._add_message("toothless", "Awake and ready to help!")
            return True
        if c == "/mute":
            self.muted = True
            self.mute_btn.configure(text="🔇  SFX OFF")
            self._add_message("toothless", "Sound effects muted.")
            return True
        if c == "/unmute":
            self.muted = False
            self.mute_btn.configure(text="🔊  SFX ON")
            play_sfx([(460, 65), (620, 80)], self.muted)
            self._add_message("toothless", "Sound effects ON!")
            return True
        if c == "/clear":
            self._delete_current_chat()
            return True
        if c == "/help":
            self._add_message(
                "toothless",
                "Local commands (0 tokens):\n/sleep — nap mode\n/idle — wake up\n/mute & /unmute — toggle SFX\n/clear — delete current chat",
            )
            return True
        return False

    def _on_send(self) -> None:
        text = self.input_box.get("1.0", "end").strip()
        if not text:
            return
        self.input_box.delete("1.0", "end")
        if text.startswith("/") and self._handle_slash_command(text):
            return
        self._add_message("user", text)
        play_sfx([(260, 60), (360, 75)], self.muted)
        self._set_walker_status("Thinking...", "thinking", ticks=40)
        threading.Thread(target=self._call_backend, args=(text,), daemon=True).start()

    def _load_saved_history(self) -> None:
        loaded: list[dict[str, object]] = []
        if DB_PATH.exists():
            try:
                with sqlite3.connect(DB_PATH) as conn:
                    conn.row_factory = sqlite3.Row
                    rows = conn.execute(
                        "SELECT role, content, model, tokens FROM chat_messages ORDER BY id ASC LIMIT 80"
                    ).fetchall()
                    loaded = [dict(r) for r in rows]
            except Exception:
                loaded = []

        if loaded:
            self.sessions[0]["title"] = "Saved Code Checks"
            for r in loaded:
                self._add_message(
                    str(r.get("role") or "toothless"),
                    str(r.get("content") or ""),
                    tokens=int(r.get("tokens") or 0),
                    model=str(r.get("model") or ""),
                )
            self._render_history()
        else:
            self._add_message(
                "toothless",
                "Hey! I'm Toothless — your Night Fury coding buddy.\n"
                "All your VS Code checks, errors, and chats save right here automatically!",
                tokens=0,
            )

    def _fetch_models(self) -> None:
        try:
            with urllib.request.urlopen(f"{API_URL}/models", timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                models = data.get("models") or []
                current = data.get("current") or ""
                if models:
                    self.root.after(0, lambda: self._update_model_menu(models, current))
        except Exception:
            pass

    def _update_model_menu(self, models: list[str], current: str) -> None:
        display_models = ["Toothless Brain"]
        for m in models:
            if m == "freellmapi:auto:toothless":
                continue
            display_models.append(m)

        self.available_models = display_models
        menu = self.model_menu["menu"]
        menu.delete(0, "end")
        for name in display_models:
            menu.add_command(
                label=name,
                command=lambda n=name: (self.selected_model.set(n), self._on_model_change(n)),
            )
        mapped_current = self._id_to_alias.get(current, current)
        if mapped_current and mapped_current in display_models:
            self.selected_model.set(mapped_current)
        else:
            self.selected_model.set("Toothless Brain")

    def _on_model_change(self, display_name: str) -> None:
        model_id = self._model_aliases.get(display_name, display_name)
        self._set_walker_status(f"Brain: {display_name}", "happy", ticks=16)

        def _post() -> None:
            try:
                payload = json.dumps({"model": model_id}).encode("utf-8")
                req = urllib.request.Request(
                    f"{API_URL}/model",
                    data=payload,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                urllib.request.urlopen(req, timeout=5)
            except Exception:
                pass

        threading.Thread(target=_post, daemon=True).start()

    def _call_backend(self, text: str) -> None:
        lang = self.selected_lang.get()
        mode = self.selected_mode.get()
        choice = self.selected_model.get()
        model = self._model_aliases.get(choice, choice)
        try:
            if mode == "chat":
                raw_msgs = self.sessions[self.current_session]["messages"]
                assert isinstance(raw_msgs, list)
                history = [
                    {
                        "role": "user" if m.get("role") == "user" else "assistant",
                        "content": str(m.get("text") or ""),
                    }
                    for m in raw_msgs[:-1][-16:]
                    if str(m.get("text") or "").strip()
                ]
                endpoint = f"{API_URL}/chat"
                body = {
                    "message": text,
                    "history": history,
                    "model": model,
                    "session_id": f"studio-{self.current_session}",
                }
            else:
                endpoint = f"{API_URL}/analyze"
                body = {
                    "action": mode,
                    "language": lang,
                    "code": text,
                    "question": text,
                    "diagnostics": [],
                    "model": model,
                }

            payload = json.dumps(body).encode("utf-8")
            req = urllib.request.Request(
                endpoint,
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                reply = data.get("result", {}).get("reply", "Done!")
                mood = data.get("result", {}).get("mood", "happy")
                tokens_info = data.get("tokens", {})
                tokens = int(tokens_info.get("total_tokens", 0) or 0)
                used_model = str(tokens_info.get("model", model))
                self.root.after(0, lambda: self._finish_reply(reply, mood, tokens, used_model))
        except Exception as exc:
            est = max(1, len(text) // 4)
            reply = (
                f"Backend not reachable ({exc}).\n"
                f"Run Start_All.bat or Run_Backend.bat to use {model}! (~{est} est. tokens)"
            )
            self.root.after(0, lambda: self._finish_reply(reply, "hint", est, model))

    def _finish_reply(self, reply: str, mood: str, tokens: int, model: str = "") -> None:
        self._add_message("toothless", reply, tokens=tokens, model=model)
        self._refresh_stats()
        m = mood if mood in self._mood_sprites else "happy"
        self._set_walker_status("Done!" if m == "happy" else "Check this!", m, ticks=18)
        play_sfx([(500, 65), (680, 90)] if m == "happy" else [(380, 70), (470, 80)], self.muted)

    def _finish_voice_prompt(self, ok: bool, text: str) -> None:
        self.mic_btn.configure(text="🎤 MIC", state="normal")
        if ok:
            existing = self.input_box.get("1.0", "end").strip()
            if existing:
                self.input_box.insert("end", " " + text)
            else:
                self.input_box.insert("1.0", text)
            self.input_box.focus_set()
            self._set_walker_status("Voice ready!", "happy", ticks=16)
        else:
            self._set_walker_status("Mic issue", "hint", ticks=16)
            self._add_message("toothless", text, tokens=0)

    def _on_mic(self) -> None:
        if self._voice_recorder is None:
            from mic_listener import VoicePromptRecorder
            self._voice_recorder = VoicePromptRecorder()

        if not self._voice_recorder.is_recording:
            ok, msg = self._voice_recorder.start()
            if ok:
                play_sfx([(460, 60), (610, 80)], self.muted)
                self.mic_btn.configure(text="⏹ STOP")
                self._set_walker_status("Listening...", "thinking", ticks=120)
            else:
                self._add_message("toothless", msg, tokens=0)
            return

        self.mic_btn.configure(text="...", state="disabled")
        self._set_walker_status("Transcribing...", "thinking", ticks=40)

        def _worker() -> None:
            assert self._voice_recorder is not None
            ok, msg = self._voice_recorder.stop_and_transcribe()
            self.root.after(0, lambda: self._finish_voice_prompt(ok, msg))

        threading.Thread(target=_worker, daemon=True).start()

    def _file_api_call(self, endpoint: str, method: str = "GET", body: dict[str, object] | None = None) -> dict[str, object]:
        try:
            data = json.dumps(body).encode("utf-8") if body is not None else None
            headers = {"Content-Type": "application/json"} if body is not None else {}
            req = urllib.request.Request(f"{API_URL}{endpoint}", data=data, headers=headers, method=method)
            with urllib.request.urlopen(req, timeout=8) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception:
            backend_dir = str(APP_DIR.parent / "backend")
            if backend_dir not in sys.path:
                sys.path.insert(0, backend_dir)
            import file_navigator as fn
            if endpoint.startswith("/files/list"):
                q = urllib.parse.parse_qs(urllib.parse.urlparse(endpoint).query)
                return fn.list_directory(q.get("path", ["~"])[0])
            if endpoint.startswith("/files/search"):
                q = urllib.parse.parse_qs(urllib.parse.urlparse(endpoint).query)
                return fn.search_files(q.get("query", [""])[0], root=q.get("root", ["~"])[0])
            if endpoint == "/files/read" and body:
                return fn.read_text_file(str(body.get("path", "")))
            if endpoint == "/files/open" and body:
                return fn.open_in_explorer(str(body.get("path", "")))
            return {"ok": False, "error": "Unsupported file operation."}

    def _open_file_navigator(self) -> None:
        p = self._pal()
        win = tk.Toplevel(self.root)
        win.title("File Navigator — Yalish's PC")
        win.geometry("680x480")
        win.configure(bg=p["bg_root"])

        state: dict[str, object] = {"cwd": "~", "entries": []}

        top = tk.Frame(win, bg=p["bg_sidebar"], padx=10, pady=8)
        top.pack(fill="x")
        for label, alias in (("Home", "~"), ("Desktop", "desktop"), ("Documents", "documents"), ("Downloads", "downloads")):
            tk.Button(
                top, text=label, command=lambda a=alias: load_dir(a),
                bg=p["pill_idle_bg"], fg=p["text"], activebackground=p["plasma"], activeforeground=p["dark"],
                relief="flat", font=("Consolas", 8, "bold"), padx=8, pady=4, cursor="hand2",
            ).pack(side="left", padx=2)

        path_var = tk.StringVar(value="~")
        search_var = tk.StringVar()

        nav_row = tk.Frame(win, bg=p["bg_root"], padx=10, pady=6)
        nav_row.pack(fill="x")
        tk.Button(
            nav_row, text="↑ Up", command=lambda: load_dir(os.path.dirname(str(state["cwd"]))),
            bg=p["btn_new_bg"], fg=p["text"], relief="flat", font=("Consolas", 8, "bold"), padx=8, pady=4, cursor="hand2",
        ).pack(side="left", padx=(0, 6))
        tk.Label(nav_row, textvariable=path_var, bg=p["bg_root"], fg=p["plasma_soft"], font=("Consolas", 8), anchor="w").pack(side="left", fill="x", expand=True)

        search_row = tk.Frame(win, bg=p["bg_root"], padx=10, pady=(0, 6))
        search_row.pack(fill="x")
        search_entry = tk.Entry(search_row, textvariable=search_var, bg=p["bg_input"], fg=p["text"], insertbackground=p["plasma"], relief="flat", font=("Segoe UI", 9))
        search_entry.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 6))

        listbox = tk.Listbox(
            win, bg=p["bg_card"], fg=p["text"], selectbackground=p["plasma"], selectforeground=p["dark"],
            highlightbackground=p["border"], highlightthickness=1, font=("Consolas", 9), activestyle="none",
        )
        listbox.pack(fill="both", expand=True, padx=10, pady=(0, 8))

        status_var = tk.StringVar(value="Double-click a folder to open, or select a file to attach.")

        def render_entries(items: list[dict[str, object]]) -> None:
            state["entries"] = items
            listbox.delete(0, "end")
            for item in items:
                prefix = "[DIR]  " if item.get("type") == "dir" else "       "
                listbox.insert("end", f"{prefix}{item.get('name', '')}")

        def load_dir(target: str) -> None:
            q = urllib.parse.urlencode({"path": target})
            res = self._file_api_call(f"/files/list?{q}")
            if not res.get("ok"):
                status_var.set(str(res.get("error", "Cannot open path.")))
                return
            state["cwd"] = str(res.get("path", target))
            path_var.set(str(state["cwd"]))
            entries = res.get("entries") or []
            assert isinstance(entries, list)
            render_entries(entries)
            status_var.set(f"{len(entries)} items")

        def run_search(_e: object = None) -> None:
            q_text = search_var.get().strip()
            if not q_text:
                load_dir(str(state["cwd"]))
                return
            q = urllib.parse.urlencode({"query": q_text, "root": str(state["cwd"])})
            res = self._file_api_call(f"/files/search?{q}")
            if not res.get("ok"):
                status_var.set(str(res.get("error", "Search failed.")))
                return
            results = res.get("results") or []
            assert isinstance(results, list)
            render_entries(results)
            status_var.set(f"Found {len(results)} match(es) for '{q_text}'")

        search_entry.bind("<Return>", run_search)
        tk.Button(
            search_row, text="Search", command=run_search,
            bg=p["plasma"], fg=p["dark"], relief="flat", font=("Consolas", 8, "bold"), padx=10, pady=4, cursor="hand2",
        ).pack(side="right")

        def selected_entry() -> dict[str, object] | None:
            sel = listbox.curselection()
            if not sel:
                return None
            entries = state["entries"]
            assert isinstance(entries, list)
            idx = sel[0]
            return entries[idx] if 0 <= idx < len(entries) else None

        def open_selected(_e: object = None) -> None:
            item = selected_entry()
            if not item:
                return
            if item.get("type") == "dir":
                load_dir(str(item.get("path", "")))
            else:
                attach_selected()

        def attach_selected() -> None:
            item = selected_entry()
            if not item:
                return
            if item.get("type") == "dir":
                load_dir(str(item.get("path", "")))
                return
            fpath = str(item.get("path", ""))
            res = self._file_api_call("/files/read", method="POST", body={"path": fpath})
            if not res.get("ok"):
                status_var.set(str(res.get("error", "Cannot read file.")))
                return
            content = str(res.get("content", ""))
            snippet = f"File: {fpath}\n```\n{content[:4000]}\n```\n"
            self.input_box.insert("end", snippet)
            self.input_box.focus_set()
            win.destroy()

        def open_explorer() -> None:
            item = selected_entry()
            target = str(item.get("path")) if item else str(state["cwd"])
            res = self._file_api_call("/files/open", method="POST", body={"path": target})
            status_var.set("Opened in Explorer." if res.get("ok") else str(res.get("error", "Failed.")))

        listbox.bind("<Double-Button-1>", open_selected)

        foot = tk.Frame(win, bg=p["bg_sidebar"], padx=10, pady=8)
        foot.pack(fill="x")
        tk.Label(foot, textvariable=status_var, bg=p["bg_sidebar"], fg=p["text_dim"], font=("Consolas", 8)).pack(side="left", fill="x", expand=True)
        tk.Button(foot, text="Open in Explorer", command=open_explorer, bg=p["pill_idle_bg"], fg=p["text"], relief="flat", font=("Consolas", 8, "bold"), padx=8, pady=4, cursor="hand2").pack(side="right", padx=(4, 0))
        tk.Button(foot, text="Attach to Prompt", command=attach_selected, bg=p["plasma"], fg=p["dark"], relief="flat", font=("Consolas", 8, "bold"), padx=10, pady=4, cursor="hand2").pack(side="right")

        load_dir("~")

    def _toggle_theme(self) -> None:
        self.theme = "light" if self.theme == "dark" else "dark"
        save_theme(self.theme)
        self._apply_theme()

    def _apply_theme(self) -> None:
        p = self._pal()
        self._load_sprites_for_theme(self.theme)

        self.root.title(p["window_title"])
        self.root.configure(bg=p["bg_root"])
        self.sidebar.configure(bg=p["bg_sidebar"], highlightbackground=p["border"])
        self.brand.configure(bg=p["bg_sidebar"])
        self.brand_title.configure(bg=p["bg_sidebar"], fg=p["plasma"])
        self.brand_sub.configure(bg=p["bg_sidebar"], fg=p["text_dim"], text=p["subtitle"])

        self.new_btn.configure(
            bg=p["btn_new_bg"],
            fg=p["text"],
            activebackground=p["plasma"],
            activeforeground=p["dark"],
            highlightbackground=p["plasma"],
        )
        self.clear_btn.configure(
            bg=p["btn_del_bg"],
            fg=p["btn_del_fg"],
            activebackground=p["btn_del_active"],
            activeforeground=p["dark"],
            highlightbackground=p["btn_del_border"],
        )
        self.recent_lbl.configure(bg=p["bg_sidebar"], fg=p["text_dim"])
        self.history_list.configure(bg=p["bg_sidebar"])

        self.model_card.configure(bg=p["bg_card"], highlightbackground=p["plasma"])
        self.model_lbl.configure(bg=p["bg_card"], fg=p["plasma_soft"])
        self.model_menu.configure(
            bg=p["bg_sidebar"],
            fg=p["text"],
            activebackground=p["plasma"],
            activeforeground=p["dark"],
            highlightbackground=p["border"],
        )
        self.model_menu["menu"].configure(
            bg=p["bg_sidebar"],
            fg=p["text"],
            activebackground=p["plasma"],
            activeforeground=p["dark"],
        )

        self.hud.configure(bg=p["bg_card"], highlightbackground=p["border"])
        self.hud_xp.configure(bg=p["bg_card"], fg=p["gold"])
        self.hud_tokens.configure(bg=p["bg_card"], fg=p["plasma_soft"])
        self.token_bar_canvas.configure(bg=p["bg_root"], highlightbackground=p["border"])
        self.token_bar_canvas.itemconfigure(self.token_bar_fill, fill=p["plasma"])

        self.theme_btn.configure(
            text="☀  LIGHT FURY" if self.theme == "dark" else "☾  NIGHT FURY",
            bg=p["bg_sidebar"],
            fg=p["plasma"],
            activebackground=p["plasma"],
            activeforeground=p["dark"],
        )
        self.mute_btn.configure(
            bg=p["bg_sidebar"],
            fg=p["text_dim"],
            activebackground=p["plasma"],
            activeforeground=p["dark"],
        )

        self.main.configure(bg=p["bg_root"])
        self.topbar.configure(bg=p["bg_sidebar"], highlightbackground=p["border"])
        self.lang_wrap.configure(bg=p["bg_sidebar"])
        self.lang_lbl.configure(bg=p["bg_sidebar"], fg=p["text_dim"])
        self.mode_wrap.configure(bg=p["bg_sidebar"])
        self.mode_lbl.configure(bg=p["bg_sidebar"], fg=p["text_dim"])

        self.chat_outer.configure(bg=p["bg_chat"], highlightbackground=p["plasma"])
        self.chat_canvas.configure(bg=p["bg_chat"])
        self.chat_inner.configure(bg=p["bg_chat"])

        self.walk_canvas.configure(bg=p["bg_root"])
        if self._walker_line_item is not None:
            self.walk_canvas.itemconfigure(self._walker_line_item, fill=p["plasma"])
        if self._bubble_text_item is not None:
            self.walk_canvas.itemconfigure(self._bubble_text_item, fill=p["plasma_soft"])
        if self._walker_item is not None:
            frames = self._walk_sprites_r if self._walker_dir > 0 else self._walk_sprites_l
            if frames:
                self.walk_canvas.itemconfigure(self._walker_item, image=frames[self._walker_frame % len(frames)])

        self.composer.configure(bg=p["bg_card"], highlightbackground=p["plasma"])
        self.input_box.configure(bg=p["bg_input"], fg=p["text"], insertbackground=p["plasma"])
        self.btns.configure(bg=p["bg_card"])
        self.mic_btn.configure(bg=p["mic_bg"], fg=p["text"], activebackground=p["plasma"], activeforeground=p["dark"])
        self.files_btn.configure(bg=p["mic_bg"], fg=p["text"], activebackground=p["plasma"], activeforeground=p["dark"])
        self.send_btn.configure(bg=p["plasma"], fg=p["dark"], activebackground=p["plasma_soft"], activeforeground=p["dark"])

        self._style_pills()
        self._render_history()
        self._reload_chat_messages()
        self._set_walker_status("Light Fury!" if self.theme == "light" else "Night Fury!", "happy", ticks=14)

    def _toggle_mute(self) -> None:
        self.muted = not self.muted
        self.mute_btn.configure(text="🔇  SFX OFF" if self.muted else "🔊  SFX ON")

    def _refresh_stats(self) -> None:
        xp, streak, today_tokens, budget = load_stats()
        self.hud_xp.configure(text=f"★ {xp} XP  •  {streak}D")
        self.hud_tokens.configure(text=f"TOKENS: {today_tokens:,} / {budget:,}")
        pct = min(1.0, today_tokens / budget) if budget else 0.0
        self.token_bar_canvas.coords(self.token_bar_fill, 0, 0, max(6, int(186 * pct)), 8)

    def _set_walker_status(self, text: str, mood: str, ticks: int = 16) -> None:
        self._walker_mood = mood
        self._walker_paused_ticks = ticks
        if self._bubble_text_item is not None:
            self.walk_canvas.itemconfigure(self._bubble_text_item, text=text)

    def _animate_walker(self) -> None:
        if self._walker_item is not None:
            if self._walker_paused_ticks > 0:
                self._walker_paused_ticks -= 1
                sprite = self._mood_sprites.get(self._walker_mood)
                if sprite:
                    self.walk_canvas.itemconfigure(self._walker_item, image=sprite)
                bob_y = 38 + (2 if self._walker_paused_ticks % 4 < 2 else 0)
                self.walk_canvas.coords(self._walker_item, self._walker_x, bob_y)
                if self._bubble_text_item is not None:
                    self.walk_canvas.coords(self._bubble_text_item, self._walker_x, 8)
            else:
                if self._bubble_text_item is not None:
                    self.walk_canvas.itemconfigure(self._bubble_text_item, text="")
                self._walker_mood = "walk"
                max_x = max(120, self._canvas_width - 52)
                self._walker_x += 4 * self._walker_dir
                if self._walker_x >= max_x:
                    self._walker_dir = -1
                elif self._walker_x <= 52:
                    self._walker_dir = 1

                frames = self._walk_sprites_r if self._walker_dir > 0 else self._walk_sprites_l
                if frames:
                    sprite = frames[self._walker_frame % len(frames)]
                    self._walker_frame += 1
                    self.walk_canvas.itemconfigure(self._walker_item, image=sprite)
                bob_y = 40 + (2 if self._walker_frame % 2 == 0 else -1)
                self.walk_canvas.coords(self._walker_item, self._walker_x, bob_y)

        self.root.after(140, self._animate_walker)

    def run(self) -> None:
        self.root.mainloop()


if __name__ == "__main__":
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    ToothlessStudioApp().run()
