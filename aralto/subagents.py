"""Subagents: several workers on the same question, each with its own context.

A subagent is not a new assistant. It is the same assistant on a separate
session, with a narrow job, run in parallel. The judge (or the main model)
reads the results afterwards. This is how one message can turn into four
independent pieces of work without mixing their memories.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Callable

from .assistant import Assistant
from .config import Config


@dataclass
class SubTask:
    name: str
    prompt: str
    mode: str = "chat"
    provider: str | None = None   # None: take one from the panel, round-robin


@dataclass
class SubResult:
    name: str
    ok: bool
    text: str
    seconds: float = 0.0
    tool_calls: list[dict] = field(default_factory=list)


def fan_out(config: Config, tasks: list[SubTask], max_workers: int | None = None) -> list[SubResult]:
    """Run every subtask in its own session, in parallel, and collect the results."""
    workers = max_workers or int(config.subagents.get("max_workers", 4))

    panel = config.debate_providers or [config.chat_provider]

    def run(indexed: tuple[int, SubTask]) -> SubResult:
        index, task = indexed
        assistant = Assistant(config, session=f"subagent/{task.name}")
        provider = task.provider or panel[index % len(panel)]
        try:
            answer = assistant.ask(task.prompt, mode=task.mode, provider=provider)
            return SubResult(task.name, True, answer.text, answer.seconds, answer.tool_calls)
        except Exception as exc:  # one worker failing must not sink the rest
            return SubResult(task.name, False, f"{type(exc).__name__}: {exc}")
        finally:
            assistant.close()

    with ThreadPoolExecutor(max_workers=min(workers, max(1, len(tasks)))) as pool:
        return list(pool.map(run, list(enumerate(tasks))))


def synthesise(question: str, results: list[SubResult], assistant: Assistant) -> str:
    """Fold the subagent results into one answer using the configured judge."""
    board = "\n\n".join(f"[{r.name}{'' if r.ok else ' FAILED'}] {r.text}" for r in results)
    judge = assistant.providers[assistant.config.judge]
    return judge.complete([
        {"role": "system", "content": "You are the judge. Combine the worker reports into one "
                                      "answer for the user: what was found, what failed, next step."},
        {"role": "user", "content": f"Question: {question}\n\n{board}"},
    ])
