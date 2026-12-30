"""Pick how a message gets answered.

Three routes, chosen from the message itself, so a cheap question never pays
for a debate and an action never gets answered with prose:

* `chat`   - one model, with memory context;
* `debate` - a decision that benefits from several models and a judge;
* `tools`  - the message asks the machine to do something.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

DEBATE_HINTS = (
    "devo", "vale a pena", "qual o melhor", "qual escolher", "comparar", "comparação",
    "should i", "worth it", "which is better", "compare", "trade-off", "tradeoff",
    "prós e contras", "pros and cons", "decidir", "decide", "recomenda", "recommend",
    "opiniao", "opinião", "risco", "risky", "arquitetura", "architecture",
)
TOOL_HINTS = (
    "rode", "roda", "executa", "execute", "run ", "shell", "comando", "command",
    "liste", "list ", "lembra", "lembre", "remember", "agenda", "lembrete", "remind",
    "liga", "desliga", "turn on", "turn off", "abre ", "open ", "adiciona", "add ",
    "disco", "disk", "cpu", "memória ram", "uptime", "status",
)
EXPLICIT = {"!": "tools", "?debate": "debate", "?chat": "chat"}


@dataclass
class Route:
    mode: str
    reason: str
    question: str = ""

    def __str__(self) -> str:
        return f"{self.mode} ({self.reason})"


def route(message: str) -> Route:
    text = message.strip()
    if not text:
        return Route("chat", "empty message")
    for prefix, mode in EXPLICIT.items():
        if text.startswith(prefix) and prefix != "!":
            return Route(mode, f"explicit {prefix}", text[len(prefix):].strip())
    if text.startswith("!"):
        return Route("tools", "explicit !", text[1:].strip())

    low = text.lower()
    tool_score = sum(1 for hint in TOOL_HINTS if hint in low)
    debate_score = sum(1 for hint in DEBATE_HINTS if hint in low)
    # A question mark on a decision word is a strong debate signal.
    if debate_score and ("?" in text or low.startswith(("devo", "should"))):
        debate_score += 1
    if tool_score > debate_score:
        return Route("tools", f"action words ({tool_score})", text)
    if debate_score:
        return Route("debate", f"decision words ({debate_score})", text)
    if len(text.split()) <= 2 and not re.search(r"[?!]", text):
        return Route("chat", "short message", text)
    return Route("chat", "default", text)
