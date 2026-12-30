"""One memory for every channel.

SQLite with FTS5. Three things live here:

* `messages` - the conversation, per session, so a chat started on the CLI
  continues in the browser;
* `facts`    - durable things worth keeping ("prefers metric", "standup at 9");
* `events`   - reminders and anything scheduled.

`recall()` is the retrieval path: full-text search over messages and facts,
newest first, which is what gets pasted into the prompt as context.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    session TEXT NOT NULL,
    role TEXT NOT NULL,
    text TEXT NOT NULL,
    meta TEXT
);
CREATE INDEX IF NOT EXISTS messages_session ON messages(session, ts);

CREATE TABLE IF NOT EXISTS facts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    topic TEXT NOT NULL,
    text TEXT NOT NULL,
    source TEXT
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    kind TEXT NOT NULL,
    when_ts REAL,
    text TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0
);

CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(text, content='messages', content_rowid='id');
CREATE VIRTUAL TABLE IF NOT EXISTS facts_fts USING fts5(text, content='facts', content_rowid='id');

CREATE TRIGGER IF NOT EXISTS messages_ai AFTER INSERT ON messages BEGIN
    INSERT INTO messages_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE TRIGGER IF NOT EXISTS messages_ad AFTER DELETE ON messages BEGIN
    INSERT INTO messages_fts(messages_fts, rowid, text) VALUES ('delete', old.id, old.text);
END;
CREATE TRIGGER IF NOT EXISTS facts_ai AFTER INSERT ON facts BEGIN
    INSERT INTO facts_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE TRIGGER IF NOT EXISTS facts_ad AFTER DELETE ON facts BEGIN
    INSERT INTO facts_fts(facts_fts, rowid, text) VALUES ('delete', old.id, old.text);
END;
"""


@dataclass
class Hit:
    kind: str
    ts: float
    text: str
    score: float = 0.0

    def line(self) -> str:
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(self.ts))
        return f"[{when}] {self.kind}: {self.text}"


class Memory:
    def __init__(self, path: str) -> None:
        self.path = path
        Path(path).expanduser().parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(Path(path).expanduser()))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.db.commit()

    def close(self) -> None:
        self.db.close()

    # --- conversation ------------------------------------------------------
    def add_message(self, session: str, role: str, text: str, **meta: Any) -> int:
        cur = self.db.execute(
            "INSERT INTO messages(ts, session, role, text, meta) VALUES (?,?,?,?,?)",
            (time.time(), session, role, text, json.dumps(meta) if meta else None),
        )
        self.db.commit()
        return int(cur.lastrowid)

    def history(self, session: str, limit: int = 12) -> list[dict[str, str]]:
        rows = self.db.execute(
            "SELECT role, text FROM messages WHERE session=? ORDER BY id DESC LIMIT ?",
            (session, limit),
        ).fetchall()
        return [{"role": r["role"], "content": r["text"]} for r in reversed(rows)]

    # --- facts -------------------------------------------------------------
    def remember(self, text: str, topic: str = "general", source: str = "user") -> int:
        cur = self.db.execute(
            "INSERT INTO facts(ts, topic, text, source) VALUES (?,?,?,?)",
            (time.time(), topic, text, source),
        )
        self.db.commit()
        return int(cur.lastrowid)

    def forget(self, fact_id: int) -> bool:
        cur = self.db.execute("DELETE FROM facts WHERE id=?", (fact_id,))
        self.db.commit()
        return cur.rowcount > 0

    def facts(self, topic: str | None = None, limit: int = 50) -> list[sqlite3.Row]:
        if topic:
            return self.db.execute(
                "SELECT * FROM facts WHERE topic=? ORDER BY id DESC LIMIT ?", (topic, limit)
            ).fetchall()
        return self.db.execute(
            "SELECT * FROM facts ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()

    # --- events ------------------------------------------------------------
    def add_event(self, kind: str, text: str, when_ts: float | None = None) -> int:
        cur = self.db.execute(
            "INSERT INTO events(ts, kind, when_ts, text) VALUES (?,?,?,?)",
            (time.time(), kind, when_ts, text),
        )
        self.db.commit()
        return int(cur.lastrowid)

    def pending_events(self, limit: int = 20) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT * FROM events WHERE done=0 ORDER BY COALESCE(when_ts, ts) LIMIT ?", (limit,)
        ).fetchall()

    def complete_event(self, event_id: int) -> bool:
        cur = self.db.execute("UPDATE events SET done=1 WHERE id=?", (event_id,))
        self.db.commit()
        return cur.rowcount > 0

    # --- retrieval ---------------------------------------------------------
    def recall(self, query: str, limit: int = 6) -> list[Hit]:
        """Full-text search over facts and messages; falls back to LIKE.

        The query is sanitized into quoted terms so user text can never be
        parsed as FTS5 syntax.
        """
        terms = [t for t in re.findall(r"\w+", query.lower()) if len(t) > 2][:8]
        if not terms:
            return []
        match = " OR ".join(f'"{t}"' for t in terms)
        hits: list[Hit] = []
        try:
            for row in self.db.execute(
                """SELECT f.text, f.ts, bm25(facts_fts) AS score FROM facts_fts
                   JOIN facts f ON f.id = facts_fts.rowid
                   WHERE facts_fts MATCH ? ORDER BY score LIMIT ?""",
                (match, limit),
            ):
                hits.append(Hit("fact", row["ts"], row["text"], -row["score"]))
            for row in self.db.execute(
                """SELECT m.text, m.ts, m.role, bm25(messages_fts) AS score FROM messages_fts
                   JOIN messages m ON m.id = messages_fts.rowid
                   WHERE messages_fts MATCH ? ORDER BY score LIMIT ?""",
                (match, limit),
            ):
                hits.append(Hit(f"message/{row['role']}", row["ts"], row["text"], -row["score"]))
        except sqlite3.OperationalError:
            hits = self._like(query, limit)
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:limit]

    def _like(self, query: str, limit: int) -> list[Hit]:
        pattern = f"%{query.strip()}%"
        out: list[Hit] = []
        for row in self.db.execute(
            "SELECT text, ts FROM facts WHERE text LIKE ? ORDER BY id DESC LIMIT ?", (pattern, limit)
        ):
            out.append(Hit("fact", row["ts"], row["text"]))
        for row in self.db.execute(
            "SELECT text, ts, role FROM messages WHERE text LIKE ? ORDER BY id DESC LIMIT ?",
            (pattern, limit),
        ):
            out.append(Hit(f"message/{row['role']}", row["ts"], row["text"]))
        return out

    def context(self, query: str, limit: int = 6) -> str:
        """A short block of recalled lines, ready to paste into a prompt."""
        hits = self.recall(query, limit)
        return "\n".join(h.line() for h in hits)

    def stats(self) -> dict[str, int]:
        def count(table: str) -> int:
            return int(self.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])

        return {"messages": count("messages"), "facts": count("facts"), "events": count("events")}


def summarise(hits: Iterable[Hit], limit: int = 5) -> str:
    return "\n".join(h.line() for h in list(hits)[:limit])
