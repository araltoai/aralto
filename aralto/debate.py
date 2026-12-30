"""Debate with a judge.

Instead of trusting one model with a consequential question, ARALTO asks
several, lets them see each other's answers, then hands everything to a judge
with an explicit rubric. The judge returns a decision, what it adopted and what
it dropped, so the reasoning survives the answer.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable

from .providers import Provider

DEBATER_SYSTEM = (
    "You are {name}, one of several models answering the same question for one user. "
    "Be concrete and short: at most 6 sentences. State your recommendation first, "
    "then the one risk you would watch. Never invent facts you were not given."
)

CRITIC_SYSTEM = (
    "You are {name}. Critique the other answers below: name what they got right, "
    "what is wrong or missing, and what you would change in your own answer. "
    "Two or three sentences. No preamble."
)

JUDGE_SYSTEM = (
    "You are the judge of a panel of models. You get the question, the positions and "
    "the critiques. Decide. Reply in exactly this shape:\n"
    "DECISION: <one paragraph, the answer the user should act on>\n"
    "ADOPTED: <what you kept, and from whom>\n"
    "DROPPED: <what you rejected, and why>"
)


@dataclass
class DebateResult:
    question: str
    positions: dict[str, str] = field(default_factory=dict)
    critiques: dict[str, str] = field(default_factory=dict)
    verdict: str = ""
    seconds: float = 0.0

    def decision(self) -> str:
        for line in self.verdict.splitlines():
            if line.upper().startswith("DECISION:"):
                return line.split(":", 1)[1].strip()
        return self.verdict.strip()

    def as_dict(self) -> dict[str, object]:
        return {
            "question": self.question,
            "positions": self.positions,
            "critiques": self.critiques,
            "verdict": self.verdict,
            "decision": self.decision(),
            "seconds": round(self.seconds, 2),
        }


def run_debate(
    question: str,
    providers: list[Provider],
    judge: Provider,
    context: str = "",
    rounds: int = 1,
    on_event: Callable[[str, str], None] | None = None,
) -> DebateResult:
    """Ask every provider, optionally let them critique, then let the judge decide."""
    started = time.time()
    result = DebateResult(question=question)
    preamble = f"Context from memory:\n{context}\n\n" if context.strip() else ""
    prompt = f"{preamble}Question: {question}"

    def emit(kind: str, text: str) -> None:
        if on_event:
            on_event(kind, text)

    for provider in providers:
        answer = provider.complete(
            [
                {"role": "system", "content": DEBATER_SYSTEM.format(name=provider.name)},
                {"role": "user", "content": prompt},
            ]
        )
        result.positions[provider.name] = answer
        emit("position", f"{provider.name}: {answer}")

    if rounds > 1 and len(result.positions) > 1:
        board = "\n\n".join(f"Answer from {name}: {text}" for name, text in result.positions.items())
        for provider in providers:
            critique = provider.complete(
                [
                    {"role": "system", "content": CRITIC_SYSTEM.format(name=provider.name)},
                    {"role": "user", "content": f"Question: {question}\n\n{board}"},
                ]
            )
            result.critiques[provider.name] = critique
            emit("critique", f"{provider.name}: {critique}")

    transcript = [f"Question: {question}"]
    transcript += [f"Answer from {name}: {text}" for name, text in result.positions.items()]
    transcript += [f"Critique from {name}: {text}" for name, text in result.critiques.items()]
    result.verdict = judge.complete(
        [
            {"role": "system", "content": JUDGE_SYSTEM},
            {"role": "user", "content": "\n\n".join(transcript)},
        ]
    )
    emit("verdict", result.verdict)
    result.seconds = time.time() - started
    return result
