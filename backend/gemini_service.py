"""Gemini integration for Toothless with structured feedback and token evaluation."""

from __future__ import annotations

import json
import os
import urllib.request
from typing import Any

from dotenv import load_dotenv
from pydantic import BaseModel, Field

load_dotenv(dotenv_path=os.path.join(os.path.dirname(__file__), "..", ".env"))

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
FREELLMAPI_URL = os.getenv("FREELLMAPI_URL", "http://127.0.0.1:31415/v1").rstrip("/")
FREELLMAPI_KEY = os.getenv("FREELLMAPI_KEY", "").strip()


class CodeIssue(BaseModel):
    line: int = Field(description="1-based line number where the issue appears (0 if general)")
    severity: str = Field(default="warning", description="error | warning | info")
    message: str = Field(description="Short hint or explanation of what is wrong")
    hint: str = Field(default="", description="Actionable nudge without spoiling the entire solution")


class ToothlessResponse(BaseModel):
    mood: str = Field(default="happy", description="happy | thinking | hint | error | celebrate | sleepy")
    sound: str = Field(default="hint", description="wake | thinking | happy | error | hint")
    reply: str = Field(description="Short, fun, dragon-flavored study feedback (max 3-4 sentences)")
    issues: list[CodeIssue] = Field(default_factory=list)


PERSONA_INSTRUCTIONS = {
    "socratic": (
        "You are Toothless, a playful, curious dragon study companion helping a student learn "
        "C++, Python, HTML, and JavaScript. NEVER dump the full corrected file right away. "
        "Point out where the mistake is and give a clear hint so the student fixes it themselves."
    ),
    "friendly": (
        "You are Toothless, a warm and encouraging dragon tutor. Explain mistakes simply "
        "with short examples for C++, Python, HTML, and JavaScript."
    ),
    "strict": (
        "You are Toothless, a sharp-eyed dragon mentor. Be concise, point out logic bugs, "
        "edge cases, and bad habits in C++, Python, HTML, and JavaScript without sugar-coating."
    ),
}

CHAT_SYSTEM_PROMPT = (
    "You are Toothless, a helpful, friendly, general-purpose AI assistant with a playful dragon "
    "personality. Answer questions on ANY topic naturally and in as much detail as they need, "
    "using markdown (headings, lists, code blocks) where it helps."
)
CHAT_HISTORY_LIMIT = 20


class GeminiService:
    def __init__(self) -> None:
        self.api_key = os.getenv("GEMINI_API_KEY", "").strip()
        self.model = os.getenv("GEMINI_MODEL", "freellmapi:auto:toothless").strip()
        self.persona = os.getenv("TOOTHLESS_PERSONA", "socratic").strip().lower()
        self._client = None

        if self.api_key and self.api_key != "your_gemini_api_key_here":
            try:
                from google import genai  # type: ignore

                self._client = genai.Client(api_key=self.api_key)
            except Exception as exc:
                print(f"[Toothless] Could not initialize Gemini client: {exc}")

    @property
    def configured(self) -> bool:
        return self._client is not None

    def set_model(self, model_name: str) -> str:
        cleaned = (model_name or "").strip().replace("models/", "")
        if cleaned:
            self.model = cleaned
        return self.model

    def _list_ollama_models(self) -> list[str]:
        try:
            with urllib.request.urlopen(f"{OLLAMA_URL}/api/tags", timeout=1.5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return [f"ollama:{m['name']}" for m in data.get("models", []) if m.get("name")]
        except Exception:
            return []

    def _call_ollama(self, *, model_name: str, prompt: str, estimated_input: int) -> dict[str, Any]:
        payload = json.dumps({
            "model": model_name,
            "prompt": prompt,
            "format": "json",
            "stream": False,
            "keep_alive": "15m",
            "options": {"num_predict": 220},
        }).encode("utf-8")
        req = urllib.request.Request(
            f"{OLLAMA_URL}/api/generate",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            return {
                "result": ToothlessResponse(
                    mood="error",
                    sound="error",
                    reply=(
                        f"Could not reach Ollama for '{model_name}' ({exc}). "
                        "Make sure Ollama is running and the model is pulled."
                    ),
                    issues=[],
                ).model_dump(),
                "tokens": {
                    "model": f"ollama:{model_name}",
                    "estimated_input_tokens": estimated_input,
                    "prompt_tokens": 0,
                    "output_tokens": 0,
                    "total_tokens": 0,
                    "live_api": False,
                },
            }

        raw_text = (data.get("response") or "{}").strip()
        try:
            parsed = ToothlessResponse.model_validate(json.loads(raw_text))
        except Exception:
            parsed = ToothlessResponse(
                mood="hint",
                sound="hint",
                reply=raw_text[:600] or "Hmm, my tail slipped — try again!",
                issues=[],
            )

        prompt_tokens = int(data.get("prompt_eval_count", 0) or estimated_input)
        output_tokens = int(data.get("eval_count", 0) or max(1, len(raw_text) // 4))
        total_tokens = prompt_tokens + output_tokens
        return {
            "result": parsed.model_dump(),
            "tokens": {
                "model": f"ollama:{model_name}",
                "estimated_input_tokens": estimated_input,
                "prompt_tokens": prompt_tokens,
                "output_tokens": output_tokens,
                "total_tokens": total_tokens,
                "live_api": True,
            },
        }

    def _list_freellmapi_models(self) -> list[str]:
        if not FREELLMAPI_KEY:
            return []
        try:
            req = urllib.request.Request(
                f"{FREELLMAPI_URL}/models",
                headers={"Authorization": f"Bearer {FREELLMAPI_KEY}"},
            )
            with urllib.request.urlopen(req, timeout=2.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                ids = [f"freellmapi:{m['id']}" for m in data.get("data", []) if m.get("id")]
                # Keep routing presets + top models so dropdown stays clean
                return ids[:12] if ids else ["freellmapi:auto"]
        except Exception:
            return []

    def _call_freellmapi(self, *, model_name: str, prompt: str, estimated_input: int) -> dict[str, Any]:
        payload = json.dumps({
            "model": model_name or "auto",
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.4,
        }).encode("utf-8")
        req = urllib.request.Request(
            f"{FREELLMAPI_URL}/chat/completions",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {FREELLMAPI_KEY}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            return {
                "result": ToothlessResponse(
                    mood="error",
                    sound="error",
                    reply=f"FreeLLMAPI error on '{model_name}': {exc}",
                    issues=[],
                ).model_dump(),
                "tokens": {
                    "model": f"freellmapi:{model_name}",
                    "estimated_input_tokens": estimated_input,
                    "prompt_tokens": 0,
                    "output_tokens": 0,
                    "total_tokens": 0,
                    "live_api": False,
                },
            }

        choices = data.get("choices") or []
        raw_text = ""
        if choices:
            raw_text = (choices[0].get("message", {}).get("content") or "").strip()

        # Strip optional ```json ... ``` fences from OpenAI-compatible responses
        cleaned = raw_text
        if cleaned.startswith("```"):
            lines = cleaned.splitlines()
            if len(lines) >= 3:
                cleaned = "\n".join(lines[1:-1]).strip()

        try:
            parsed = ToothlessResponse.model_validate(json.loads(cleaned))
        except Exception:
            parsed = ToothlessResponse(
                mood="happy",
                sound="happy",
                reply=raw_text[:600] or "Hmm, my tail slipped — try again!",
                issues=[],
            )

        usage = data.get("usage") or {}
        prompt_tokens = int(usage.get("prompt_tokens", 0) or estimated_input)
        output_tokens = int(usage.get("completion_tokens", 0) or max(1, len(raw_text) // 4))
        total_tokens = int(usage.get("total_tokens", prompt_tokens + output_tokens) or (prompt_tokens + output_tokens))
        routed_model = str(data.get("model") or model_name)
        return {
            "result": parsed.model_dump(),
            "tokens": {
                "model": f"freellmapi:{routed_model}",
                "estimated_input_tokens": estimated_input,
                "prompt_tokens": prompt_tokens,
                "output_tokens": output_tokens,
                "total_tokens": total_tokens,
                "live_api": True,
            },
        }

    def list_available_models(self) -> list[str]:
        freellm_models = self._list_freellmapi_models()
        ollama_models = self._list_ollama_models()
        fallback = [
            "gemini-4-helium",
            "gemini-4-carbon",
            "gemini-4-hydrogen",
            "gemini-4-neon",
            "gemini-4-argon",
            "gemini-2.5-pro",
            "gemini-3.8-flash",
            "gemini-2.5-flash",
        ]
        gemini_models = fallback
        if self._client:
            try:
                skip_tokens = ("image", "banana", "tts", "embedding", "imagen", "veo", "aqa")
                found: list[str] = []
                for m in self._client.models.list():
                    name = getattr(m, "name", "")
                    if not name.startswith("models/gemini"):
                        continue
                    short = name.replace("models/", "")
                    if any(tok in short.lower() for tok in skip_tokens):
                        continue
                    actions = (
                        getattr(m, "supported_actions", None)
                        or getattr(m, "supported_generation_methods", None)
                        or []
                    )
                    if not actions or "generateContent" in actions:
                        found.append(short)
                if found:
                    gemini_models = sorted(set(found), reverse=True)
            except Exception:
                pass

        combined = freellm_models + ollama_models + gemini_models
        if self.model in combined:
            combined.remove(self.model)
            combined.insert(0, self.model)
        return combined

    def _build_prompt(
        self,
        *,
        action: str,
        language: str,
        code: str,
        question: str = "",
        diagnostics: list[str] | None = None,
    ) -> str:
        persona = PERSONA_INSTRUCTIONS.get(self.persona, PERSONA_INSTRUCTIONS["socratic"])

        # General study / conversation mode when user asks a non-code question or uses 'chat'
        if action == "chat" or (not code.strip() and question.strip()):
            return (
                "You are Toothless, a playful, smart, dragon-themed AI study companion and friend. "
                "The user may ask about ANY topic (science, math, history, exam prep, productivity, "
                "study tips, or casual conversation — not just code). "
                "Give a clear, helpful, fun answer in 2-5 concise sentences.\n\n"
                f"User message: {question or code}\n\n"
                "Return ONLY valid JSON matching this schema:\n"
                '{"mood": "happy|hint|thinking|celebrate", "sound": "happy|hint", '
                '"reply": "your helpful response", "issues": []}'
            )

        diag_text = "\n".join(f"- {d}" for d in (diagnostics or [])) or "None reported."
        task_map = {
            "check": "Inspect the student's code for bugs, syntax issues, logic mistakes, or bad practices.",
            "hint": "Give one small, clever hint for the student's code or question without spoiling the answer.",
            "explain": "Explain what this code does and why any issue happens in plain language.",
            "quiz": "Ask one quick, fun question to test the student's understanding of this code.",
        }
        task = task_map.get(action, task_map["check"])

        return (
            f"{persona}\n\n"
            f"Task: {task}\n"
            f"Language: {language}\n"
            f"Question from student: {question or '(none)'}\n"
            f"VS Code diagnostics:\n{diag_text}\n\n"
            f"Code:\n```{language}\n{code}\n```\n\n"
            "Return ONLY valid JSON matching this schema:\n"
            '{"mood": "happy|hint|error|celebrate", "sound": "happy|hint|error", '
            '"reply": "short response", "issues": [{"line": 1, "severity": "error|warning|info", '
            '"message": "short issue", "hint": "nudge"}]}\n'
            "If there are no issues, set issues to [], mood to 'celebrate', and sound to 'happy'."
        )

    def estimate_tokens(self, text: str, model: str | None = None) -> int:
        # Instant local estimate (~4 chars per token) so /analyze avoids an extra
        # round-trip network call. Exact token counts come back in usage_metadata!
        return max(1, len(text) // 4)

    def chat(
        self,
        *,
        message: str,
        history: list[dict[str, str]] | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        active_model = (model or self.model).strip().replace("models/", "")
        turns = [
            {"role": turn["role"], "content": turn["content"]}
            for turn in (history or [])[-CHAT_HISTORY_LIMIT:]
            if turn.get("role") in ("user", "assistant")
            and isinstance(turn.get("content"), str)
            and turn["content"].strip()
        ]
        turns.append({"role": "user", "content": message})
        messages = [{"role": "system", "content": CHAT_SYSTEM_PROMPT}, *turns]
        estimated_input = self.estimate_tokens(
            "\n".join(m["content"] for m in messages), model=active_model
        )

        def response(
            reply: str,
            *,
            model_label: str = active_model,
            prompt_tokens: int = 0,
            output_tokens: int = 0,
            total_tokens: int = 0,
            live: bool = False,
            mood: str = "happy",
            sound: str = "happy",
        ) -> dict[str, Any]:
            return {
                "result": ToothlessResponse(
                    mood=mood, sound=sound, reply=reply, issues=[]
                ).model_dump(),
                "tokens": {
                    "model": model_label,
                    "estimated_input_tokens": estimated_input,
                    "prompt_tokens": prompt_tokens,
                    "output_tokens": output_tokens,
                    "total_tokens": total_tokens or (prompt_tokens + output_tokens),
                    "live_api": live,
                },
            }

        def failure(reply: str) -> dict[str, Any]:
            return response(reply, mood="error", sound="error")

        empty_reply = "Hmm, my tail slipped — try again!"

        def post_json(url: str, body: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
            req = urllib.request.Request(
                url,
                data=json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json", **headers},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=120) as resp:
                return json.loads(resp.read().decode("utf-8"))

        if active_model.startswith("ollama:"):
            name = active_model.split("ollama:", 1)[1]
            try:
                data = post_json(
                    f"{OLLAMA_URL}/api/chat",
                    {
                        "model": name,
                        "messages": messages,
                        "stream": False,
                        "keep_alive": "15m",
                        "options": {"num_predict": 1024},
                    },
                    {},
                )
                text = ((data.get("message") or {}).get("content") or "").strip()
            except Exception as exc:
                return failure(
                    f"Could not reach Ollama for '{name}' ({exc}). "
                    "Make sure Ollama is running and the model is pulled."
                )
            return response(
                text or empty_reply,
                prompt_tokens=int(data.get("prompt_eval_count", 0) or estimated_input),
                output_tokens=int(data.get("eval_count", 0) or max(1, len(text) // 4)),
                live=True,
            )

        if active_model.startswith("freellmapi:"):
            name = active_model.split("freellmapi:", 1)[1] or "auto"
            try:
                data = post_json(
                    f"{FREELLMAPI_URL}/chat/completions",
                    {"model": name, "messages": messages, "temperature": 0.7},
                    {"Authorization": f"Bearer {FREELLMAPI_KEY}"},
                )
                choices = data.get("choices") or [{}]
                text = ((choices[0].get("message") or {}).get("content") or "").strip()
            except Exception as exc:
                return failure(f"FreeLLMAPI error on '{name}': {exc}")
            usage = data.get("usage") or {}
            return response(
                text or empty_reply,
                model_label=f"freellmapi:{data.get('model') or name}",
                prompt_tokens=int(usage.get("prompt_tokens", 0) or estimated_input),
                output_tokens=int(usage.get("completion_tokens", 0) or max(1, len(text) // 4)),
                total_tokens=int(usage.get("total_tokens", 0) or 0),
                live=True,
            )

        if not self._client:
            return response(
                "Add your GEMINI_API_KEY to .env to wake up my full dragon brain!",
                mood="hint",
                sound="wake",
            )

        try:
            from google.genai import types  # type: ignore

            # Gemini names the assistant role "model" and expects a user turn first.
            first_user = next(i for i, t in enumerate(turns) if t["role"] == "user")
            result = self._client.models.generate_content(
                model=active_model,
                contents=[
                    {
                        "role": "model" if t["role"] == "assistant" else "user",
                        "parts": [{"text": t["content"]}],
                    }
                    for t in turns[first_user:]
                ],
                config=types.GenerateContentConfig(
                    system_instruction=CHAT_SYSTEM_PROMPT,
                    temperature=0.7,
                ),
            )
            text = (result.text or "").strip()
        except Exception as exc:
            return failure(self._friendly_gemini_error(active_model, str(exc)))

        usage = getattr(result, "usage_metadata", None)
        return response(
            text or empty_reply,
            prompt_tokens=int(getattr(usage, "prompt_token_count", 0) or 0),
            output_tokens=int(getattr(usage, "candidates_token_count", 0) or 0),
            total_tokens=int(getattr(usage, "total_token_count", 0) or 0),
            live=True,
        )

    @staticmethod
    def _friendly_gemini_error(model_name: str, err_msg: str) -> str:
        if "403" in err_msg or "PERMISSION_DENIED" in err_msg:
            return (
                f"Gemini returned 403 for '{model_name}': this API key/project needs billing "
                "enabled (or a different Google AI Studio project/key with free-tier access) "
                "at https://aistudio.google.com/billing."
            )
        if "429" in err_msg or "RESOURCE_EXHAUSTED" in err_msg:
            return (
                f"Rate limit hit on '{model_name}'. Try waiting a moment or switching "
                "to another model in the dropdown!"
            )
        return f"Gemini error on '{model_name}': {err_msg[:260]}"

    def analyze(
        self,
        *,
        action: str,
        language: str,
        code: str,
        question: str = "",
        diagnostics: list[str] | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        if action == "chat" and not code.strip():
            return self.chat(message=question, model=model)

        active_model = (model or self.model).strip().replace("models/", "")
        prompt = self._build_prompt(
            action=action,
            language=language,
            code=code,
            question=question,
            diagnostics=diagnostics,
        )
        estimated_input = self.estimate_tokens(prompt, model=active_model)

        if active_model.startswith("freellmapi:"):
            return self._call_freellmapi(
                model_name=active_model.split("freellmapi:", 1)[1],
                prompt=prompt,
                estimated_input=estimated_input,
            )

        if active_model.startswith("ollama:"):
            return self._call_ollama(
                model_name=active_model.split("ollama:", 1)[1],
                prompt=prompt,
                estimated_input=estimated_input,
            )

        if not self._client:
            return {
                "result": ToothlessResponse(
                    mood="hint",
                    sound="wake",
                    reply=(
                        "Add your GEMINI_API_KEY to .env to wake up my full dragon brain! "
                        f"(Your snippet would use ~{estimated_input} input tokens.)"
                    ),
                    issues=[],
                ).model_dump(),
                "tokens": {
                    "model": active_model,
                    "estimated_input_tokens": estimated_input,
                    "prompt_tokens": 0,
                    "output_tokens": 0,
                    "total_tokens": 0,
                    "live_api": False,
                },
            }

        from google.genai import types  # type: ignore

        try:
            response = self._client.models.generate_content(
                model=active_model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.4,
                ),
            )
        except Exception as exc:
            friendly = self._friendly_gemini_error(active_model, str(exc))
            return {
                "result": ToothlessResponse(
                    mood="error",
                    sound="error",
                    reply=friendly,
                    issues=[],
                ).model_dump(),
                "tokens": {
                    "model": active_model,
                    "estimated_input_tokens": estimated_input,
                    "prompt_tokens": 0,
                    "output_tokens": 0,
                    "total_tokens": 0,
                    "live_api": False,
                },
            }

        raw_text = (response.text or "{}").strip()
        try:
            parsed = ToothlessResponse.model_validate(json.loads(raw_text))
        except Exception:
            parsed = ToothlessResponse(
                mood="hint",
                sound="hint",
                reply=raw_text[:400] or "Hmm, my tail slipped — try asking again!",
                issues=[],
            )

        usage = getattr(response, "usage_metadata", None)
        prompt_tokens = int(getattr(usage, "prompt_token_count", 0) or 0)
        output_tokens = int(getattr(usage, "candidates_token_count", 0) or 0)
        total_tokens = int(getattr(usage, "total_token_count", prompt_tokens + output_tokens) or 0)

        return {
            "result": parsed.model_dump(),
            "tokens": {
                "model": active_model,
                "estimated_input_tokens": estimated_input,
                "prompt_tokens": prompt_tokens,
                "output_tokens": output_tokens,
                "total_tokens": total_tokens,
                "live_api": True,
            },
        }
