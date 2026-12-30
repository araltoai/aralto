"""A walkthrough that needs no model: memory, debate, tools and subagents.

    python -m aralto demo

It writes to a temporary database, so it never touches your real memory.
"""
from __future__ import annotations

import os
import tempfile
from dataclasses import replace

from . import config as config_mod
from .assistant import Assistant
from .subagents import SubTask, fan_out, synthesise


def _rule(title: str) -> None:
    print(f"\n=== {title} " + "=" * max(0, 58 - len(title)))


def run(config) -> int:
    tmp = tempfile.mkdtemp(prefix="aralto-demo-")
    config = config_mod.offline(replace(config, db_path=os.path.join(tmp, "demo.db")))
    assistant = Assistant(config, session="demo")

    _rule("1. one memory, written once")
    assistant.tools.call("remember", {"text": "trabalha em São Paulo, fuso America/Sao_Paulo",
                                     "topic": "profile"})
    assistant.tools.call("remember", {"text": "prefere respostas curtas, sem enfeite",
                                     "topic": "preference"})
    assistant.memory.add_message("phone", "user", "reunião com o fornecedor na quinta às 15h")
    print(assistant.tools.call("recall", {"query": "fornecedor quinta"}).output)
    print("  ^ a message written in another channel, found by the same memory")
    print(assistant.tools.call("recall", {"query": "respostas curtas"}).output)
    print("  ^ a fact, kept once and recalled by meaning")

    _rule("2. one model for a simple question")
    answer = assistant.ask("como está o tempo?")
    print(f"route: {answer.mode} ({answer.reason})")
    print(answer.text)

    _rule("3. several models and a judge for a decision")
    answer = assistant.ask("devo migrar o banco de sqlite para postgres agora?")
    print(f"route: {answer.mode} ({answer.reason})")
    for name, text in answer.debate.positions.items():
        print(f"  {name}: {text}")
    print(f"  judge: {answer.text}")

    _rule("4. the same assistant acting on the machine")
    answer = assistant.ask("!sistema" if os.name == "nt" else "!disco")
    print(f"route: {answer.mode} ({answer.reason})")
    for call in answer.tool_calls:
        print(f"  tool {call['tool']} -> ok={call['ok']}")
    print(answer.text)

    _rule("5. subagents: three workers, one answer")
    tasks = [
        SubTask("risk", "o que pode dar errado ao migrar o banco?"),
        SubTask("cost", "quanto custa em tempo e dinheiro?"),
        SubTask("alternative", "qual o caminho mais simples?"),
    ]
    results = fan_out(config, tasks)
    for result in results:
        print(f"  [{result.name}] {result.text[:110]}")
    print("  judge:", synthesise("devo migrar o banco?", results, assistant)[:200])

    _rule("done")
    print(f"database used for this demo: {config.db_file}")
    print("your real memory was not touched")
    assistant.close()
    return 0
