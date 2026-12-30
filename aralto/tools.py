"""Tools: the part of the assistant that can actually do something.

Every tool is a plain Python method with a JSON schema. `Tools.call()` is the
only door: it checks the name, runs the tool, and returns text. Nothing here
takes a model's word for permission - the allowlist is in the config, and a
command that is not on it never runs.

Local models do not all support native tool calls, so the calling convention is
a single JSON object in the reply:

    {"tool": "shell", "arguments": {"cmd": "df -h"}}

`parse_tool_call()` reads that, and the loop in `assistant.py` feeds the result
back until the model answers in prose.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import time
import urllib.request
from pathlib import Path
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Callable

from .config import Config
from .memory import Memory

MAX_OUTPUT = 4000


def allowed(cmd: str, allow: list[str], case_insensitive: bool | None = None) -> bool:
    """Is `cmd` covered by the allowlist?

    A listed command matches on a word boundary, so `dir` allows `dir /b` but
    never `dirty`. Windows compares case-insensitively.
    """
    if case_insensitive is None:
        case_insensitive = os.name == "nt"
    text = cmd.strip()
    if case_insensitive:
        text = text.lower()
    for item in allow:
        candidate = item.strip()
        if case_insensitive:
            candidate = candidate.lower()
        if text == candidate or text.startswith(candidate + " "):
            return True
    return False


def split_command(cmd: str) -> list[str] | str:
    """POSIX gets argv (no shell); Windows needs cmd.exe for builtins like dir/ver."""
    if os.name == "nt":
        return cmd
    return shlex.split(cmd)


@dataclass
class ToolResult:
    ok: bool
    output: str

    def __str__(self) -> str:
        return self.output


def _clip(text: str, limit: int = MAX_OUTPUT) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[:limit] + "\n[...truncated]"


def parse_when(text: str, now: datetime | None = None) -> float:
    """Turn '10m', '+2h', '2026-01-02 09:00' or 'tomorrow 09:00' into a timestamp."""
    now = now or datetime.now()
    text = text.strip().lower()
    rel = re.fullmatch(r"\+?(\d+)\s*(m|min|h|hora|horas|d|dia|dias)", text)
    if rel:
        amount = int(rel.group(1))
        unit = rel.group(2)[0]
        delta = {"m": timedelta(minutes=amount), "h": timedelta(hours=amount),
                 "d": timedelta(days=amount)}[unit]
        return (now + delta).timestamp()
    for pattern, delta in ((r"amanh[aã]\s+(\d{1,2}):(\d{2})", "day"), (r"hoje\s+(\d{1,2}):(\d{2})", "today")):
        found = re.fullmatch(pattern, text)
        if found:
            hour, minute = int(found.group(1)), int(found.group(2))
            base = now + timedelta(days=1) if delta == "day" else now
            return base.replace(hour=hour, minute=minute, second=0, microsecond=0).timestamp()
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%d/%m/%Y %H:%M"):
        try:
            return datetime.strptime(text, fmt).timestamp()
        except ValueError:
            continue
    raise ValueError(f"cannot read time {text!r}: use '+10m', '2h', 'tomorrow 09:00' or '2026-01-02 09:00'")


class Tools:
    """The tool registry. Construct once, call from any channel."""

    def __init__(self, config: Config, memory: Memory) -> None:
        self.config = config
        self.memory = memory
        self.registry: dict[str, Callable[..., ToolResult]] = {
            "shell": self.shell,
            "remember": self.remember,
            "recall": self.recall,
            "remind": self.remind,
            "agenda": self.agenda,
            "home": self.home,
            "read_file": self.read_file,
            "phone": self.phone,
            "email_send": self.email_send,
        }

    # --- schema ------------------------------------------------------------
    def specs(self) -> list[dict[str, Any]]:
        return [
            {"name": "shell", "description": "Run one allowlisted command on this machine.",
             "parameters": {"type": "object", "properties": {"cmd": {"type": "string"}},
                            "required": ["cmd"]}},
            {"name": "remember", "description": "Keep a durable fact in memory.",
             "parameters": {"type": "object", "properties": {
                 "text": {"type": "string"}, "topic": {"type": "string"}},
                 "required": ["text"]}},
            {"name": "recall", "description": "Search memory for earlier facts and messages.",
             "parameters": {"type": "object", "properties": {"query": {"type": "string"}},
                            "required": ["query"]}},
            {"name": "remind", "description": "Create a reminder ('+10m', 'tomorrow 09:00').",
             "parameters": {"type": "object", "properties": {
                 "text": {"type": "string"}, "when": {"type": "string"}},
                 "required": ["text", "when"]}},
            {"name": "agenda", "description": "List reminders and today's calendar entries.",
             "parameters": {"type": "object", "properties": {}}},
            {"name": "home", "description": "Switch a device through the local home bridge.",
             "parameters": {"type": "object", "properties": {
                 "device": {"type": "string"}, "action": {"type": "string",
                 "enum": ["on", "off", "status"]}}, "required": ["device", "action"]}},
            {"name": "read_file", "description": "Read a text file inside the workspace.",
             "parameters": {"type": "object", "properties": {"path": {"type": "string"}},
                            "required": ["path"]}},
            {"name": "phone", "description": "Ask the phone over ADB (battery, notifications, screen).",
             "parameters": {"type": "object", "properties": {"action": {"type": "string"}},
                            "required": ["action"]}},
            {"name": "email_send", "description": "Send an email through the configured SMTP account.",
             "parameters": {"type": "object", "properties": {
                 "to": {"type": "string"}, "subject": {"type": "string"}, "body": {"type": "string"}},
                 "required": ["to", "subject", "body"]}},
        ]

    def call(self, name: str, arguments: dict[str, Any] | None = None) -> ToolResult:
        handler = self.registry.get(name)
        if handler is None:
            return ToolResult(False, f"unknown tool {name!r}; available: {', '.join(self.registry)}")
        try:
            return handler(**(arguments or {}))
        except TypeError as exc:
            return ToolResult(False, f"bad arguments for {name}: {exc}")
        except Exception as exc:  # a tool failure is data, not a crash
            return ToolResult(False, f"{name} failed: {exc}")

    # --- tools -------------------------------------------------------------
    def shell(self, cmd: str) -> ToolResult:
        if not allowed(cmd, self.config.shell_allow):
            return ToolResult(False, f"refused: {cmd!r} is not on shell_allow "
                                     f"({', '.join(self.config.shell_allow)})")
        try:
            done = subprocess.run(split_command(cmd), capture_output=True, text=True,
                                  timeout=self.config.shell_timeout,
                                  shell=os.name == "nt")
        except subprocess.TimeoutExpired:
            return ToolResult(False, f"timeout after {self.config.shell_timeout}s: {cmd}")
        except FileNotFoundError as exc:
            return ToolResult(False, f"not installed: {exc}")
        body = (done.stdout or "") + (("\n" + done.stderr) if done.stderr else "")
        return ToolResult(done.returncode == 0, _clip(body) or "(no output)")

    def remember(self, text: str, topic: str = "general") -> ToolResult:
        fact_id = self.memory.remember(text, topic=topic, source="assistant")
        return ToolResult(True, f"remembered #{fact_id} ({topic}): {text}")

    def recall(self, query: str) -> ToolResult:
        hits = self.memory.recall(query)
        if not hits:
            return ToolResult(True, f"nothing in memory about {query!r}")
        return ToolResult(True, "\n".join(h.line() for h in hits))

    def remind(self, text: str, when: str) -> ToolResult:
        when_ts = parse_when(when)
        event_id = self.memory.add_event("reminder", text, when_ts)
        stamp = datetime.fromtimestamp(when_ts).strftime("%Y-%m-%d %H:%M")
        return ToolResult(True, f"reminder #{event_id} set for {stamp}: {text}")

    def agenda(self) -> ToolResult:
        lines: list[str] = []
        for row in self.memory.pending_events():
            when = row["when_ts"] or row["ts"]
            lines.append(f"#{row['id']} {datetime.fromtimestamp(when):%Y-%m-%d %H:%M} {row['text']}")
        for entry in self.calendar_today():
            lines.append(f"calendar {entry}")
        return ToolResult(True, "\n".join(lines) or "nothing scheduled")

    def calendar_today(self) -> list[str]:
        """Read today's VEVENTs from the configured .ics file (no dependencies)."""
        path = Path(self.config.calendar_ics).expanduser()
        if not path.exists():
            return []
        today = datetime.now().strftime("%Y%m%d")
        out: list[str] = []
        summary = ""
        with path.open(encoding="utf-8", errors="replace") as fh:
            for raw in fh:
                line = raw.strip()
                if line.startswith("SUMMARY:"):
                    summary = line.split(":", 1)[1]
                elif line.startswith("DTSTART") and today in line:
                    stamp = line.split(":", 1)[1]
                    hour = f"{stamp[9:11]}:{stamp[11:13]}" if "T" in stamp else "all day"
                    out.append(f"{hour} {summary}")
        return out

    def home(self, device: str, action: str) -> ToolResult:
        if not self.config.home_api:
            return ToolResult(False, "home_api is not configured (set it to your local bridge URL)")
        if action not in {"on", "off", "status"}:
            return ToolResult(False, f"action must be on, off or status, not {action!r}")
        payload = json.dumps({"device": device, "action": action}).encode()
        request = urllib.request.Request(f"{self.config.home_api.rstrip('/')}/switch",
                                         data=payload, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return ToolResult(True, _clip(response.read().decode(errors="replace")))
        except Exception as exc:
            return ToolResult(False, f"home bridge error: {exc}")

    def read_file(self, path: str) -> ToolResult:
        root = Path(self.config.workspace_dir).expanduser().resolve()
        target = Path(path).expanduser().resolve()
        try:
            target.relative_to(root)
        except ValueError:
            return ToolResult(False, f"refused: {path!r} is outside the workspace")
        if not target.is_file():
            return ToolResult(False, f"not a file: {path}")
        if target.stat().st_size > 1_000_000:
            return ToolResult(False, "refused: file larger than 1 MB")
        return ToolResult(True, _clip(target.read_text(encoding="utf-8", errors="replace")))

    def phone(self, action: str) -> ToolResult:
        commands = {
            "battery": ["adb", "shell", "dumpsys", "battery"],
            "notifications": ["adb", "shell", "dumpsys", "notification", "--noredact"],
            "devices": ["adb", "devices"],
        }
        if action not in commands:
            return ToolResult(False, f"action must be one of {', '.join(commands)}")
        try:
            done = subprocess.run(commands[action], capture_output=True, text=True, timeout=20)
        except FileNotFoundError:
            return ToolResult(False, "adb is not installed on this machine")
        except subprocess.TimeoutExpired:
            return ToolResult(False, "adb timed out")
        return ToolResult(done.returncode == 0, _clip(done.stdout + done.stderr) or "(no output)")

    def email_send(self, to: str, subject: str, body: str) -> ToolResult:
        import smtplib
        from email.message import EmailMessage

        settings = self.config.email
        host = settings.get("smtp_host")
        user = os.environ.get(settings.get("user_env", ""), "")
        password = os.environ.get(settings.get("password_env", ""), "")
        if not host or not user or not password:
            return ToolResult(False, "email is not configured (smtp_host plus the user/password "
                                     "environment variables)")
        message = EmailMessage()
        message["From"], message["To"], message["Subject"] = user, to, subject
        message.set_content(body)
        with smtplib.SMTP_SSL(host, 465, timeout=30) as smtp:
            smtp.login(user, password)
            smtp.send_message(message)
        return ToolResult(True, f"sent to {to}")


def parse_tool_call(text: str) -> tuple[str, dict[str, Any]] | None:
    """Read a tool call out of a model reply: a JSON object with a 'tool' key."""
    decoder = json.JSONDecoder()
    for start in (i for i, ch in enumerate(text) if ch == "{"):
        try:
            data, _ = decoder.raw_decode(text[start:])
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and "tool" in data:
            return str(data["tool"]), dict(data.get("arguments") or {})
    return None
