"""Command line: the smallest channel ARALTO has.

    python -m aralto chat                 # conversation, keeps memory
    python -m aralto ask "devo migrar?"    # one question, routed
    python -m aralto debate "vale a pena?" # panel + judge, shows the transcript
    python -m aralto remember "..." / recall "..."
    python -m aralto agenda
    python -m aralto tools                # what the tools can do
    python -m aralto media foto.jpg       # describe a photo, audio, video or file
    python -m aralto agents "pergunta"    # fan out to subagents, then judge
    python -m aralto serve --port 8765
    python -m aralto demo                 # offline walkthrough, no model needed
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import __version__
from . import config as config_mod
from .assistant import Assistant
from .subagents import SubTask, fan_out, synthesise


def _print_answer(answer, show_tools: bool = True) -> None:
    if show_tools and answer.tool_calls:
        for call in answer.tool_calls:
            mark = "ok" if call["ok"] else "fail"
            print(f"  [tool {call['tool']} {mark}] {call['output'].splitlines()[0][:100]}")
    print(answer.text)
    print(f"  -- {answer.mode} ({answer.reason}) in {answer.seconds:.2f}s")


def cmd_chat(config, args) -> int:
    assistant = Assistant(config, session=args.session)
    print(f"ARALTO {__version__} - {', '.join(config.providers)}. Ctrl+D to leave.")
    while True:
        try:
            line = input("\nvoce> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not line:
            continue
        if line in {"sair", "exit", "quit"}:
            return 0
        try:
            _print_answer(assistant.ask(line))
        except Exception as exc:
            print(f"error: {type(exc).__name__}: {exc}")


def cmd_ask(config, args) -> int:
    assistant = Assistant(config, session=args.session)
    answer = assistant.ask(" ".join(args.text), mode=args.mode)
    if args.json:
        print(json.dumps(answer.as_dict(), ensure_ascii=False, indent=2))
    else:
        _print_answer(answer)
    return 0


def cmd_debate(config, args) -> int:
    assistant = Assistant(config, session=args.session)
    answer = assistant.ask(" ".join(args.text), mode="debate",
                           on_event=lambda kind, text: print(f"  [{kind}] {text}"))
    print("\n" + answer.text)
    return 0


def cmd_memory(config, args) -> int:
    assistant = Assistant(config, session=args.session)
    if args.action == "remember":
        print(assistant.tools.call("remember", {"text": " ".join(args.text),
                                                "topic": args.topic}).output)
    else:
        print(assistant.tools.call("recall", {"query": " ".join(args.text)}).output)
    return 0


def cmd_agenda(config, args) -> int:
    assistant = Assistant(config, session=args.session)
    print(assistant.tools.call("agenda").output)
    return 0


def cmd_tools(config, args) -> int:
    assistant = Assistant(config, session=args.session)
    for spec in assistant.tools.specs():
        args_ = ", ".join(spec["parameters"].get("properties", {})) or "-"
        print(f"{spec['name']:<12} {spec['description']}\n{'':<12} args: {args_}")
    print(f"\nshell allowlist: {', '.join(config.shell_allow)}")
    return 0


def cmd_media(config, args) -> int:
    from .media import describe

    vision = None
    if config.vision_provider:
        vision = Assistant(config, session="media").providers[config.vision_provider]
    print(describe(args.path, config, vision))
    return 0


def cmd_agents(config, args) -> int:
    question = " ".join(args.text)
    tasks = [SubTask(name, f"{question}\n\nFocus: {focus}") for name, focus in (
        ("risk", "what can go wrong, and how to notice it early"),
        ("cost", "what it costs in time, money and attention"),
        ("alternative", "the simplest option that still solves it"),
    )]
    results = fan_out(config, tasks)
    for result in results:
        print(f"[{result.name}{'' if result.ok else ' FAILED'}] {result.text[:160]}")
    assistant = Assistant(config, session=args.session)
    print("\n" + synthesise(question, results, assistant))
    return 0


def cmd_serve(config, args) -> int:
    from .server import serve

    serve(config, host=args.host, port=args.port)
    return 0


def cmd_demo(config, args) -> int:
    from .demo import run

    return run(config)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="aralto", description="Multi-model personal assistant")
    parser.add_argument("--config", help="path to aralto.json", default=None)
    parser.add_argument("--offline", action="store_true",
                        help="use the offline mock providers instead of real models")
    parser.add_argument("--session", default="cli", help="memory session name")
    parser.add_argument("--version", action="version", version=f"aralto {__version__}")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("chat", help="interactive conversation").set_defaults(func=cmd_chat)

    ask = sub.add_parser("ask", help="one question")
    ask.add_argument("text", nargs="+")
    ask.add_argument("--mode", choices=["chat", "debate", "tools"])
    ask.add_argument("--json", action="store_true")
    ask.set_defaults(func=cmd_ask)

    debate = sub.add_parser("debate", help="panel + judge, with the transcript")
    debate.add_argument("text", nargs="+")
    debate.set_defaults(func=cmd_debate)

    memory = sub.add_parser("memory", help="remember or recall")
    memory.add_argument("action", choices=["remember", "recall"])
    memory.add_argument("text", nargs="+")
    memory.add_argument("--topic", default="general")
    memory.set_defaults(func=cmd_memory)

    sub.add_parser("agenda", help="reminders and today's calendar").set_defaults(func=cmd_agenda)
    sub.add_parser("tools", help="list tools").set_defaults(func=cmd_tools)

    media = sub.add_parser("media", help="describe a photo, audio, video or file")
    media.add_argument("path")
    media.set_defaults(func=cmd_media)

    agents = sub.add_parser("agents", help="fan out to subagents and judge the results")
    agents.add_argument("text", nargs="+")
    agents.set_defaults(func=cmd_agents)

    serve = sub.add_parser("serve", help="HTTP channel")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    serve.set_defaults(func=cmd_serve)

    sub.add_parser("demo", help="offline walkthrough").set_defaults(func=cmd_demo)

    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 1
    config = config_mod.load(args.config)
    if args.offline:
        config = config_mod.offline(config)
    if args.command in {"ask", "debate", "memory", "agenda", "agents"} and not os.path.isdir(
            os.path.dirname(os.path.abspath(config.db_file))):
        os.makedirs(os.path.dirname(os.path.abspath(config.db_file)), exist_ok=True)
    return args.func(config, args)


if __name__ == "__main__":
    sys.exit(main())
