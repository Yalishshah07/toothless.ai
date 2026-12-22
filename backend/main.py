"""FastAPI backend + WebSocket hub for Toothless (VS Code <-> Local Brain <-> Avatar Popup)."""

from __future__ import annotations

import asyncio
import os
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from file_navigator import (
    list_directory,
    open_in_explorer,
    parse_file_intent,
    read_text_file,
    search_files,
)
from gemini_service import GeminiService
from token_store import TokenStore
from voice_commands import parse_voice_command

load_dotenv(dotenv_path=os.path.join(os.path.dirname(__file__), "..", ".env"))

DAILY_BUDGET = int(os.getenv("TOOTHLESS_DAILY_TOKEN_BUDGET", "100000"))

app = FastAPI(title="Toothless Local Backend", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

store = TokenStore()
gemini = GeminiService()


class ConnectionHub:
    """Broadcasts live state, speech bubbles, and dragon SFX cues to Avatar & VS Code."""

    def __init__(self) -> None:
        self.clients: set[WebSocket] = set()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self.clients.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self.clients.discard(ws)

    async def broadcast(self, event: dict[str, Any]) -> None:
        dead: list[WebSocket] = []
        for client in self.clients:
            try:
                await client.send_json(event)
            except Exception:
                dead.append(client)
        for ws in dead:
            self.clients.discard(ws)


hub = ConnectionHub()


class AnalyzeRequest(BaseModel):
    action: str = Field(default="check", description="check | hint | explain | quiz")
    language: str = Field(default="python", description="cpp | python | html | javascript")
    code: str
    question: str = ""
    diagnostics: list[str] = Field(default_factory=list)
    model: str | None = None
    session_id: str = "default"


class ModelSelectRequest(BaseModel):
    model: str


class EstimateRequest(BaseModel):
    code: str
    language: str = "python"
    question: str = ""


class VoiceCommandRequest(BaseModel):
    transcript: str


class ChatRequest(BaseModel):
    message: str
    history: list[dict[str, str]] = Field(default_factory=list)
    model: str | None = None
    session_id: str = "default"


class FilePathRequest(BaseModel):
    path: str


@app.get("/health")
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "gemini_configured": gemini.configured,
        "model": gemini.model,
        "connected_clients": len(hub.clients),
    }


@app.get("/models")
async def models() -> dict[str, Any]:
    available = await asyncio.to_thread(gemini.list_available_models)
    return {
        "current": gemini.model,
        "models": available,
    }


@app.post("/model")
async def select_model(req: ModelSelectRequest) -> dict[str, Any]:
    active = gemini.set_model(req.model)
    await hub.broadcast({"type": "model", "model": active})
    return {"current": active}


@app.get("/stats")
async def stats() -> dict[str, Any]:
    return store.get_summary(daily_budget=DAILY_BUDGET)


@app.get("/history")
async def history(limit: int = 120) -> dict[str, Any]:
    return {"messages": store.get_history(limit=limit)}


@app.delete("/history")
async def delete_history() -> dict[str, Any]:
    deleted = store.clear_history()
    return {"deleted": deleted}


@app.post("/estimate")
async def estimate(req: EstimateRequest) -> dict[str, Any]:
    prompt = gemini._build_prompt(
        action="check",
        language=req.language,
        code=req.code,
        question=req.question,
    )
    return {
        "estimated_input_tokens": gemini.estimate_tokens(prompt),
        "model": gemini.model,
    }


@app.post("/analyze")
async def analyze(req: AnalyzeRequest) -> dict[str, Any]:
    await hub.broadcast(
        {
            "type": "state",
            "mood": "thinking",
            "sound": "thinking",
            "message": f"Sniffing your {req.language} code...",
        }
    )

    payload = await asyncio.to_thread(
        gemini.analyze,
        action=req.action,
        language=req.language,
        code=req.code,
        question=req.question,
        diagnostics=req.diagnostics,
        model=req.model,
    )

    result = payload["result"]
    tokens = payload["tokens"]

    logged = store.log_usage(
        action=req.action,
        language=req.language,
        model=tokens["model"],
        estimated_input_tokens=tokens["estimated_input_tokens"],
        prompt_tokens=tokens["prompt_tokens"],
        output_tokens=tokens["output_tokens"],
        total_tokens=tokens["total_tokens"],
        issues_found=len(result.get("issues", [])),
    )

    # Save both the user's code/error context and Toothless's reply to chat history
    user_summary = req.question.strip() or f"[{req.language.upper()} {req.action}]\n{req.code[:800]}"
    if req.diagnostics:
        user_summary += "\nErrors:\n" + "\n".join(f"- {d}" for d in req.diagnostics[:5])
    store.save_message(
        session_id=req.session_id,
        role="user",
        language=req.language,
        action=req.action,
        content=user_summary,
        model=tokens["model"],
        tokens=int(tokens.get("prompt_tokens", 0) or 0),
    )
    reply_text = str(result.get("reply") or "")
    issues = result.get("issues") or []
    if issues:
        issue_lines = "\n".join(
            f"• Line {it.get('line', '?')}: {it.get('message', '')}" for it in issues[:6]
        )
        reply_text = f"{reply_text}\n\nIssues:\n{issue_lines}" if reply_text else issue_lines
    store.save_message(
        session_id=req.session_id,
        role="toothless",
        language=req.language,
        action=req.action,
        content=reply_text,
        model=tokens["model"],
        tokens=int(tokens.get("total_tokens", 0) or 0),
    )

    response_data = {
        "type": "feedback",
        "action": req.action,
        "language": req.language,
        "result": result,
        "tokens": tokens,
        "stats": logged["summary"],
        "xp_gained": logged["xp_gained"],
    }

    await hub.broadcast(response_data)
    return response_data


@app.post("/chat")
async def chat(req: ChatRequest) -> dict[str, Any]:
    msg = (req.message or "").strip()
    if not msg:
        return {
            "type": "feedback",
            "action": "chat",
            "language": "general",
            "result": {"mood": "hint", "sound": "hint", "reply": "Say or type something first!", "issues": []},
            "tokens": {"model": gemini.model, "estimated_input_tokens": 0, "prompt_tokens": 0, "output_tokens": 0, "total_tokens": 0, "live_api": False},
            "stats": store.get_summary(daily_budget=DAILY_BUDGET),
            "xp_gained": 0,
        }

    file_hit = await asyncio.to_thread(parse_file_intent, msg)
    if file_hit is not None:
        reply_text = str(file_hit.get("summary") or "Done.")
        result = {"mood": "happy", "sound": "happy", "reply": reply_text, "issues": [], "file_data": file_hit.get("data")}
        tokens = {"model": "local-file-navigator", "estimated_input_tokens": 0, "prompt_tokens": 0, "output_tokens": 0, "total_tokens": 0, "live_api": False}
        store.save_message(session_id=req.session_id, role="user", language="general", action="chat", content=msg, model="local-file-navigator", tokens=0)
        store.save_message(session_id=req.session_id, role="toothless", language="general", action="chat", content=reply_text, model="local-file-navigator", tokens=0)
        response_data = {
            "type": "feedback",
            "action": "chat",
            "language": "general",
            "result": result,
            "tokens": tokens,
            "stats": store.get_summary(daily_budget=DAILY_BUDGET),
            "xp_gained": 0,
        }
        await hub.broadcast(response_data)
        return response_data

    await hub.broadcast(
        {
            "type": "state",
            "mood": "thinking",
            "sound": "thinking",
            "message": "Thinking...",
        }
    )

    payload = await asyncio.to_thread(
        gemini.chat,
        message=msg,
        history=req.history,
        model=req.model,
    )
    result = payload["result"]
    tokens = payload["tokens"]

    logged = store.log_usage(
        action="chat",
        language="general",
        model=tokens["model"],
        estimated_input_tokens=tokens["estimated_input_tokens"],
        prompt_tokens=tokens["prompt_tokens"],
        output_tokens=tokens["output_tokens"],
        total_tokens=tokens["total_tokens"],
        issues_found=0,
    )
    store.save_message(
        session_id=req.session_id,
        role="user",
        language="general",
        action="chat",
        content=msg,
        model=tokens["model"],
        tokens=int(tokens.get("prompt_tokens", 0) or 0),
    )
    reply_text = str(result.get("reply") or "")
    store.save_message(
        session_id=req.session_id,
        role="toothless",
        language="general",
        action="chat",
        content=reply_text,
        model=tokens["model"],
        tokens=int(tokens.get("total_tokens", 0) or 0),
    )
    response_data = {
        "type": "feedback",
        "action": "chat",
        "language": "general",
        "result": result,
        "tokens": tokens,
        "stats": logged["summary"],
        "xp_gained": logged["xp_gained"],
    }
    await hub.broadcast(response_data)
    return response_data


@app.get("/files/list")
async def files_list(path: str = "~", max_entries: int = 80) -> dict[str, Any]:
    return await asyncio.to_thread(list_directory, path=path, max_entries=max_entries)


@app.get("/files/search")
async def files_search(query: str, root: str = "~", max_results: int = 30, max_depth: int = 4) -> dict[str, Any]:
    return await asyncio.to_thread(search_files, query=query, root=root, max_results=max_results, max_depth=max_depth)


@app.post("/files/read")
async def files_read(req: FilePathRequest) -> dict[str, Any]:
    return await asyncio.to_thread(read_text_file, path=req.path)


@app.post("/files/open")
async def files_open(req: FilePathRequest) -> dict[str, Any]:
    return await asyncio.to_thread(open_in_explorer, path=req.path)


@app.post("/voice-command")
async def voice_command(req: VoiceCommandRequest) -> dict[str, Any]:
    parsed = parse_voice_command(req.transcript)
    intent = parsed["intent"]

    if intent == "mute":
        event = {"type": "control", "command": "mute", "message": "Shh... dragon stealth mode."}
    elif intent == "unmute":
        event = {"type": "control", "command": "unmute", "sound": "wake", "message": "*happy dragon chirp*"}
    elif intent == "stats":
        summary = store.get_summary(daily_budget=DAILY_BUDGET)
        today = summary["today"]
        event = {
            "type": "stats",
            "sound": "hint",
            "message": f"Today: {today['total_tokens']} / {today['daily_budget']} tokens ({today['budget_percent']}%).",
            "stats": summary,
        }
    elif intent in {"check", "hint", "explain", "quiz"}:
        # VS Code listens for this and sends the active file/selection
        event = {
            "type": "trigger_vscode",
            "action": intent,
            "sound": "wake",
            "message": f"Got it! Asking VS Code for '{intent}'...",
        }
    else:
        event = {
            "type": "state",
            "mood": "hint",
            "sound": "hint",
            "message": f"Heard '{req.transcript}' — try: check, hint, explain, quiz, stats, mute.",
        }

    await hub.broadcast(event)
    return {"parsed": parsed, "event": event}


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket) -> None:
    await hub.connect(ws)
    try:
        await ws.send_json(
            {
                "type": "welcome",
                "mood": "happy",
                "sound": "wake",
                "message": "Toothless is awake and watching your code!",
                "stats": store.get_summary(daily_budget=DAILY_BUDGET),
            }
        )
        while True:
            msg = await ws.receive_json()
            if msg.get("type") == "ping":
                await ws.send_json({"type": "pong"})
    except WebSocketDisconnect:
        hub.disconnect(ws)
    except Exception:
        hub.disconnect(ws)
