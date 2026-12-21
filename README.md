# Toothless — Local AI Study Companion

A local, interactive study buddy powered by **Gemini**, designed to connect to **VS Code**, check your **C++, Python, HTML, and JavaScript** code, track your **token usage**, react with **dragon-like sound effects**, and float on your screen as a **Toothless** avatar.

## Folder Structure

```text
toothless/
├── backend/            # FastAPI server + Gemini API + SQLite token tracker + voice command parser
├── avatar/             # Electron always-on-top floating Toothless popup (speech bubble, SFX, assets)
├── vscode-extension/   # VS Code extension (inline hints, selection check, status bar token meter)
├── .env.example        # Copy to .env and add your GEMINI_API_KEY
└── PROGRESS.md         # Checkpoint log so you can resume anytime
```

## Quick Start

### 1. Configure your API key
Copy `.env.example` to `.env` and set your Gemini API key:
```powershell
Copy-Item .env.example .env
```

### 2. Start the Python Backend
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn main:app --host 127.0.0.1 --port 8765 --reload
```
API docs will be at `http://127.0.0.1:8765/docs`.

### 3. Start the Floating Toothless Avatar
```powershell
cd avatar
npm install
npm start
```
Right now it uses a built-in placeholder dragon SVG and Web Audio synthesized dragon SFX.
Drop your custom files into:
- `avatar/assets/` (`toothless.png`, `toothless.gif`, or `toothless.glb`) — see `avatar/assets/README.md`
- `avatar/sounds/` (`wake.wav`, `thinking.wav`, `happy.wav`, `error.wav`, `hint.wav`) — see `avatar/sounds/README.md`

### 4. Launch the VS Code Extension
```powershell
cd vscode-extension
npm install
npm run compile
```
Then open `vscode-extension/` in VS Code and press **F5** to run an Extension Development Host.

## Useful Shortcuts (in VS Code)
- `Ctrl+Alt+T` — Ask Toothless to check the active file or selected code (hint-first!)
- `Ctrl+Alt+H` — Ask Toothless for a quick hint on the current selection
- `Ctrl+Alt+S` — Show Toothless token usage stats

## Voice Commands (Optional, Local)
Voice commands run locally with zero Gemini tokens for transcription (using `faster-whisper` when installed) — no live voice chat or dictation. Supported quick phrases:
- *"check my code"* / *"check this"*
- *"give me a hint"* / *"hint"*
- *"explain this"*
- *"quiz me"*
- *"stats"* / *"tokens"*
- *"mute"* / *"unmute"*
