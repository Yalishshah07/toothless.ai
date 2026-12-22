"""Local SQLite store for Toothless token evaluations, study history, and XP."""

from __future__ import annotations

import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

DB_PATH = Path(__file__).resolve().parent / "toothless.db"


class TokenStore:
    def __init__(self, db_path: Path = DB_PATH) -> None:
        self.db_path = db_path
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS token_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    day TEXT NOT NULL,
                    action TEXT NOT NULL,
                    language TEXT NOT NULL,
                    model TEXT NOT NULL,
                    estimated_input_tokens INTEGER NOT NULL DEFAULT 0,
                    prompt_tokens INTEGER NOT NULL DEFAULT 0,
                    output_tokens INTEGER NOT NULL DEFAULT 0,
                    total_tokens INTEGER NOT NULL DEFAULT 0,
                    issues_found INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS study_stats (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    xp INTEGER NOT NULL DEFAULT 0,
                    streak_days INTEGER NOT NULL DEFAULT 0,
                    last_study_day TEXT,
                    total_checks INTEGER NOT NULL DEFAULT 0,
                    clean_checks INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            conn.execute(
                """
                INSERT OR IGNORE INTO study_stats (id, xp, streak_days, last_study_day, total_checks, clean_checks)
                VALUES (1, 0, 0, NULL, 0, 0)
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS chat_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    language TEXT NOT NULL,
                    action TEXT NOT NULL,
                    content TEXT NOT NULL,
                    model TEXT NOT NULL DEFAULT '',
                    tokens INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            conn.commit()

    def save_message(
        self,
        *,
        session_id: str,
        role: str,
        language: str,
        action: str,
        content: str,
        model: str = "",
        tokens: int = 0,
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO chat_messages (created_at, session_id, role, language, action, content, model, tokens)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (now, session_id, role, (language or "python").lower(), action, content, model, int(tokens)),
            )
            conn.commit()

    def get_history(self, limit: int = 120) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, created_at, session_id, role, language, action, content, model, tokens
                FROM chat_messages
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def clear_history(self) -> int:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM chat_messages")
            conn.commit()
            return int(cur.rowcount or 0)

    def log_usage(
        self,
        *,
        action: str,
        language: str,
        model: str,
        estimated_input_tokens: int,
        prompt_tokens: int,
        output_tokens: int,
        total_tokens: int,
        issues_found: int = 0,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        today_str = now.date().isoformat()

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO token_logs (
                    created_at, day, action, language, model,
                    estimated_input_tokens, prompt_tokens, output_tokens,
                    total_tokens, issues_found
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now.isoformat(),
                    today_str,
                    action,
                    (language or "unknown").lower(),
                    model,
                    estimated_input_tokens,
                    prompt_tokens,
                    output_tokens,
                    total_tokens,
                    issues_found,
                ),
            )

            stats = conn.execute("SELECT * FROM study_stats WHERE id = 1").fetchone()
            xp_gain = 15 if issues_found == 0 and action == "check" else 10
            last_day = stats["last_study_day"]
            streak = stats["streak_days"]

            if last_day != today_str:
                if last_day and (date.fromisoformat(today_str) - date.fromisoformat(last_day)).days == 1:
                    streak += 1
                else:
                    streak = 1

            conn.execute(
                """
                UPDATE study_stats
                SET xp = xp + ?,
                    streak_days = ?,
                    last_study_day = ?,
                    total_checks = total_checks + ?,
                    clean_checks = clean_checks + ?
                WHERE id = 1
                """,
                (
                    xp_gain,
                    streak,
                    today_str,
                    1 if action == "check" else 0,
                    1 if action == "check" and issues_found == 0 else 0,
                ),
            )
            conn.commit()

        return {"xp_gained": xp_gain, "summary": self.get_summary()}

    def get_summary(self, daily_budget: int = 100_000) -> dict[str, Any]:
        today_str = date.today().isoformat()
        with self._connect() as conn:
            today = conn.execute(
                """
                SELECT
                    COUNT(*) AS requests,
                    COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens,
                    COALESCE(SUM(output_tokens), 0) AS output_tokens,
                    COALESCE(SUM(total_tokens), 0) AS total_tokens
                FROM token_logs
                WHERE day = ?
                """,
                (today_str,),
            ).fetchone()

            all_time = conn.execute(
                """
                SELECT
                    COUNT(*) AS requests,
                    COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens,
                    COALESCE(SUM(output_tokens), 0) AS output_tokens,
                    COALESCE(SUM(total_tokens), 0) AS total_tokens
                FROM token_logs
                """
            ).fetchone()

            by_lang_rows = conn.execute(
                """
                SELECT language, COUNT(*) AS requests, COALESCE(SUM(total_tokens), 0) AS total_tokens
                FROM token_logs
                GROUP BY language
                ORDER BY total_tokens DESC
                """
            ).fetchall()

            stats = conn.execute("SELECT * FROM study_stats WHERE id = 1").fetchone()

        today_total = int(today["total_tokens"])
        budget_pct = round((today_total / daily_budget) * 100, 1) if daily_budget > 0 else 0.0

        return {
            "today": {
                "day": today_str,
                "requests": int(today["requests"]),
                "prompt_tokens": int(today["prompt_tokens"]),
                "output_tokens": int(today["output_tokens"]),
                "total_tokens": today_total,
                "daily_budget": daily_budget,
                "budget_percent": min(budget_pct, 100.0),
            },
            "all_time": {
                "requests": int(all_time["requests"]),
                "prompt_tokens": int(all_time["prompt_tokens"]),
                "output_tokens": int(all_time["output_tokens"]),
                "total_tokens": int(all_time["total_tokens"]),
            },
            "by_language": [dict(row) for row in by_lang_rows],
            "study": {
                "xp": int(stats["xp"]),
                "streak_days": int(stats["streak_days"]),
                "total_checks": int(stats["total_checks"]),
                "clean_checks": int(stats["clean_checks"]),
            },
        }
