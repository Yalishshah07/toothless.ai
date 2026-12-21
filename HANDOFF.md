# Toothless — Account Handoff

Project path: `C:\Users\User\.gemini\antigravity\scratch\toothless`

## What Toothless Is
A local, interactive AI study companion named **Toothless** powered by the **Gemini API**:
- **Languages:** C++, Python, HTML, JavaScript
- **UI Theme:** Arcade style with **HTTYD / Night Fury** palette (plasma blue `#38bdf8`, deep navy `#070b14`, gold XP accents)
- **Desktop Popup:** Floating, borderless, transparent, always-on-top Windows app with mood sprites + speech bubble + dragon-like SFX
- **VS Code Integration:** Sends active file/selection + diagnostics, shows inline hints and status bar token counter
- **Voice:** Short local push-to-talk commands only (NO live voice chat / NO dictation)
- **Token Evaluation:** `count_tokens()` before sending + `usage_metadata` after each call, stored in SQLite

## User Working Preferences
- Go **step by step** using as little usage limit as possible
- **Save everything** to disk as we go
- Give **previews** and **ask questions** along the way

## Current Files
- `PROGRESS.md` — checkpoint log
- `README.md` — setup overview
- `.env.example` — API key & config template
- `backend/` — FastAPI + Gemini + SQLite token store + voice command parser
  - `main.py`, `gemini_service.py`, `token_store.py`, `voice_commands.py`, `requirements.txt`
- `avatar/assets/`
  - `sprite_sheet.jpg` (8×5 grid of Toothless moods on black background)
  - `concept_sheet.jpg` (speech bubble & state UI reference)
- `avatar/preview.html` — quick browser arcade UI preview

## Known Issue to Fix
- `preview.html` used CSS `background-size: 800% 500%`, causing neighbor sprites to bleed in and look low-res.
- Fix: Slice `sprite_sheet.jpg` using Python (Pillow/NumPy) by detecting connected/non-black bounding boxes into clean individual transparent PNGs in `avatar/assets/sprites/`.

## Environment
- Windows, Python `3.14.3`
- Node.js / npm is NOT installed (so Python desktop app is the fastest zero-Node path).
