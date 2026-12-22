"""Shared Light-Fury / Night-Fury theme palettes and sprite path helpers."""

from __future__ import annotations

import json
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
THEME_PREF_PATH = Path.home() / ".toothless_theme.json"


def load_theme() -> str:
    """Return persisted theme ('dark' or 'light'), defaulting to 'dark'."""
    try:
        if THEME_PREF_PATH.exists():
            data = json.loads(THEME_PREF_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("theme") == "light":
                return "light"
    except Exception:
        pass
    return "dark"


def save_theme(theme: str) -> None:
    """Persist selected theme ('dark' or 'light') to the user's home config."""
    normalized = "light" if theme == "light" else "dark"
    try:
        THEME_PREF_PATH.write_text(
            json.dumps({"theme": normalized}),
            encoding="utf-8",
        )
    except Exception:
        pass


def get_strips_dir(theme: str) -> Path:
    """Return the sprite strips directory for the active theme."""
    folder = "light-fury" if theme == "light" else "nightscale"
    return APP_DIR / "assets" / folder / "strips"


PET_THEMES: dict[str, dict[str, str]] = {
    "dark": {
        "bg_panel": "#091121",
        "bg_input": "#0e1a33",
        "border": "#38bdf8",
        "text_main": "#e2f1ff",
        "text_muted": "#7dd3fc",
        "btn_bg": "#102240",
        "btn_hover": "#38bdf8",
        "btn_active_fg": "#06101f",
    },
    "light": {
        "bg_panel": "#f4f9fe",
        "bg_input": "#ffffff",
        "border": "#0284c7",
        "text_main": "#0f172a",
        "text_muted": "#475569",
        "btn_bg": "#dcebf9",
        "btn_hover": "#0369a1",
        "btn_active_fg": "#ffffff",
    },
}

STUDIO_THEMES: dict[str, dict[str, str]] = {
    "dark": {
        "bg_root": "#050912",
        "bg_sidebar": "#080f1d",
        "bg_chat": "#070c17",
        "bg_card": "#0c1629",
        "bg_user": "#102341",
        "bg_bot": "#0a1324",
        "bg_input": "#0c172b",
        "border": "#1e3a5f",
        "plasma": "#38bdf8",
        "plasma_soft": "#7dd3fc",
        "gold": "#fbbf24",
        "ok": "#34d399",
        "text": "#e6f2ff",
        "text_dim": "#8fb3d9",
        "dark": "#050b16",
        "btn_new_bg": "#0e2240",
        "btn_del_bg": "#1a1122",
        "btn_del_fg": "#fda4af",
        "btn_del_border": "#881337",
        "btn_del_active": "#fb7185",
        "pill_idle_bg": "#10203a",
        "hist_active_bg": "#122444",
        "hist_hover_bg": "#17305a",
        "mic_bg": "#102240",
        "subtitle": "NIGHT FURY ARCADE",
        "window_title": "Toothless Studio — Night Fury Arcade",
    },
    "light": {
        "bg_root": "#e6f1fb",
        "bg_sidebar": "#eef6fd",
        "bg_chat": "#f3f8fe",
        "bg_card": "#fafdff",
        "bg_user": "#dbeafe",
        "bg_bot": "#ffffff",
        "bg_input": "#ffffff",
        "border": "#93b8d9",
        "plasma": "#0369a1",
        "plasma_soft": "#0284c7",
        "gold": "#b45309",
        "ok": "#047857",
        "text": "#0f172a",
        "text_dim": "#475569",
        "dark": "#ffffff",
        "btn_new_bg": "#dcebf9",
        "btn_del_bg": "#ffe4e6",
        "btn_del_fg": "#9f1239",
        "btn_del_border": "#fda4af",
        "btn_del_active": "#e11d48",
        "pill_idle_bg": "#dcebf9",
        "hist_active_bg": "#d6e8f9",
        "hist_hover_bg": "#c5dff6",
        "mic_bg": "#dcebf9",
        "subtitle": "LIGHT FURY ARCADE",
        "window_title": "Toothless Studio — Light Fury Arcade",
    },
}
