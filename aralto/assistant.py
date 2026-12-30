"""The assistant itself: memory, router, models and tools in one loop.

    assistant = Assistant(config)
    answer = assistant.ask("devo migrar o banco para postgres?")
    print(answer.text, answer.mode)

The same object serves the CLI, the HTTP channel and the subagents, which is
what makes the memory single: every channel reads and writes the same SQLite
file.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable

from . import providers as providers_mod
from .config import Config
from .debate import DebateResult, run_debate
from .memory import Memory
from .router import route
from .tools import Tools, parse_tool_call

CHAT_SYSTEM = (
    "You are ARALTO, a personal assistant running on the user's own machine. "
    "Answer in the user's language, short and concrete. You have a memory: use the "
    "recalled notes below when they matter, and say so when you are unsure. "
    "You can act on the machine only through tools."
)

TOOL_SYSTEM = (
    "You are ARALTO, a personal assistant that acts on this machine. "
    "To use a tool, reply with exactly one JSON object and nothing else:\n"
    '{{"tool": "<name>", "arguments": {{...}}}}\n'
    "Available tools:\n{tools}\n"
    "After each tool result you get the output; then either call another tool or "
    "answer the user in plain prose. Never invent tool output."
)

MAX_TOOL_STEPS = 4


@dataclass
class Answer:
    text: str
    mode: str
    reason: str
    seconds: float = 0.0
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    debate: DebateResult | None = None
    context: str = ""

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "text": self.text,
            "mode": self.mode,
            "reason": self.reason,
            "seconds": round(self.seconds, 2),
            "tool_calls": self.tool_calls,
        }
        if self.debate:
            out["debate"] = self.debate.as_dict()
        return out


class Assistant:
    def __init__(self, config: Config, session: str = "cli") -> None:
        self.config = config
        self.session = session
        self.memory = Memory(config.db_file)
        self.providers = providers_mod.build(config)
        self.tools = Tools(config, self.memory)

    # --- public ------------------------------------------------------------
    def ask(
        self,
        message: str,
        mode: str | None = None,
        on_event: Callable[[str, str], None] | None = None,
        provider: str | None = None,
    ) -> Answer:
        started = time.time()
        chosen = route(message) if mode is None else None
        mode = mode or chosen.mode
        reason = chosen.reason if chosen else "requested"
        question = chosen.question if chosen and chosen.question else message

        self.memory.add_message(self.session, "user", message)
        context = self.memory.context(message, limit=6)

        if mode == "debate":
            answer = self._debate(question, context, on_event)
        elif mode == "tools":
            answer = self._tools(question, context, on_event, provider)
        else:
            answer = self._chat(question, context, provider)
        answer.mode, answer.reason = mode, reason
        answer.context = context
        answer.seconds = time.time() - started
        self.memory.add_message(self.session, "assistant", answer.text, mode=mode)
        return answer

    # --- routes ------------------------------------------------------------
    def _chat(self, question: str, context: str, provider_name: str | None = None) -> Answer:
        provider = self.providers[provider_name or self.config.chat_provider]
        messages = [{"role": "system", "content": CHAT_SYSTEM}]
        if context:
            messages.append({"role": "system", "content": f"Recalled from memory:\n{context}"})
        messages += self.memory.history(self.session, limit=8)
        messages.append({"role": "user", "content": question})
        return Answer(provider.complete(messages), "chat", "single model")

    def _debate(
        self,
        question: str,
        context: str,
        on_event: Callable[[str, str], None] | None,
    ) -> Answer:
        panel = [self.providers[name] for name in self.config.debate_providers]
        result = run_debate(question, panel, self.providers[self.config.judge],
                            context=context, rounds=2, on_event=on_event)
        return Answer(result.decision(), "debate", "panel + judge", debate=result)

    def _tools(
        self,
        question: str,
        context: str,
        on_event: Callable[[str, str], None] | None,
        provider_name: str | None = None,
    ) -> Answer:
        provider = self.providers[provider_name or self.config.chat_provider]
        catalogue = "\n".join(
            f"- {spec['name']}: {spec['description']} args={list(spec['parameters'].get('properties', {}))}"
            for spec in self.tools.specs()
        )
        messages = [{"role": "system", "content": TOOL_SYSTEM.format(tools=catalogue)}]
        if context:
            messages.append({"role": "system", "content": f"Recalled from memory:\n{context}"})
        messages.append({"role": "user", "content": question})
        calls: list[dict[str, Any]] = []
        for _ in range(MAX_TOOL_STEPS):
            reply = provider.complete(messages)
            call = parse_tool_call(reply)
            if not call:
                return Answer(reply, "tools", "answered after tools", tool_calls=calls)
            name, arguments = call
            result = self.tools.call(name, arguments)
            calls.append({"tool": name, "arguments": arguments, "ok": result.ok,
                          "output": result.output})
            if on_event:
                on_event("tool", f"{name}({arguments}) -> {result.output}")
            messages.append({"role": "assistant", "content": reply})
            messages.append({"role": "user", "content": f"Tool result for {name}:\n{result.output}"})
        return Answer("I stopped after four tool calls without a final answer.",
                      "tools", "tool loop limit", tool_calls=calls)

    # --- housekeeping ------------------------------------------------------
    def close(self) -> None:
        self.memory.close()
