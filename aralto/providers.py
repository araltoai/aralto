"""Model providers.

One interface, several back ends:

* `OpenAICompatProvider` talks to anything that speaks the OpenAI chat
  completions API (llama.cpp server, Ollama's /v1, vLLM, LM Studio, hosted
  APIs). Keys are read from an environment variable named in the config, never
  from the repository.
* `MockProvider` answers offline, deterministically. It exists so the debate,
  router, tool loop and tests can run with no model installed at all.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Protocol

from .config import Config, ProviderConfig


class Provider(Protocol):
    name: str

    def complete(self, messages: list[dict[str, str]], **kw: Any) -> str:
        """Return the assistant text for a chat-style message list."""


class ProviderError(RuntimeError):
    pass


@dataclass
class OpenAICompatProvider:
    name: str
    base_url: str
    model: str
    api_key_env: str | None = None
    temperature: float = 0.2
    timeout: int = 120

    def __post_init__(self) -> None:
        self.base_url = self.base_url.rstrip("/")

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key_env:
            key = os.environ.get(self.api_key_env)
            if not key:
                raise ProviderError(
                    f"{self.name}: environment variable {self.api_key_env} is empty"
                )
            headers["Authorization"] = f"Bearer {key}"
        return headers

    def complete(self, messages: list[dict[str, str]], **kw: Any) -> str:
        body = {
            "model": kw.get("model", self.model),
            "messages": messages,
            "temperature": kw.get("temperature", self.temperature),
            "stream": False,
        }
        if kw.get("max_tokens"):
            body["max_tokens"] = kw["max_tokens"]
        if kw.get("tools"):
            body["tools"] = kw["tools"]
            body["tool_choice"] = kw.get("tool_choice", "auto")
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(body).encode(),
            headers=self._headers(),
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode())
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:400]
            raise ProviderError(f"{self.name}: HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise ProviderError(f"{self.name}: cannot reach {self.base_url}: {exc}") from exc
        return _text_from(payload)


def _text_from(payload: dict[str, Any]) -> str:
    """Pull the assistant text out of a chat completion, tolerating variants."""
    try:
        message = payload["choices"][0]["message"]
    except (KeyError, IndexError) as exc:
        raise ProviderError(f"unexpected response shape: {payload}") from exc
    content = message.get("content")
    if isinstance(content, list):  # some servers return content parts
        content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
    return (content or "").strip()


# --- offline provider -------------------------------------------------------

_STYLE = {
    "alpha": "Recommendation (alpha): do the smallest version that ships this week, then measure. "
             "Risk: shipping a half-migration nobody can roll back.",
    "beta": "Counterpoint (beta): before touching it, write down what breaks if the migration "
            "stops halfway. Risk: the rollback nobody tested.",
    "gamma": "Checklist (gamma): 1) backup and restore once, 2) migrate a copy, 3) run the reads "
             "against both, 4) only then switch. Risk: skipping step 1.",
}


class MockProvider:
    """Deterministic offline answers, shaped like a real debate participant.

    The text is built from the actual prompt so a reader can follow the flow
    (question -> positions -> critique -> verdict) without a model server.
    """

    def __init__(self, name: str) -> None:
        self.name = name
        self.calls: list[list[dict[str, str]]] = []

    def complete(self, messages: list[dict[str, str]], **kw: Any) -> str:
        self.calls.append(messages)
        system = next((m["content"] for m in messages if m["role"] == "system"), "")
        user = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
        question = _question_of(user)
        if user.startswith("Tool result for"):
            first = user.splitlines()[1] if len(user.splitlines()) > 1 else ""
            return f"Done. The machine answered: {first.strip()[:200]}"
        if "acts on this machine" in system:
            return _mock_tool_call(question)
        if "judge" in system.lower() or self.name == "judge":
            return self._verdict(question, messages)
        if "critique" in system.lower() or "review the other" in system.lower():
            return (f"{self.name}: the other answers agree on the direction of {question!r}; "
                    f"none of them says who owns the rollback. Add that and the answer is usable.")
        return f"{_STYLE.get(self.name, 'Answer')} On {question!r}."

    def _verdict(self, question: str, messages: list[dict[str, str]]) -> str:
        positions = [m["content"] for m in messages if m["role"] == "user"]
        names = list(dict.fromkeys(re.findall(r"from (\w+):", " ".join(positions))))
        voices = f"the panel ({', '.join(names)})" if names else "the workers"
        return (f"Decision on {question!r}: {voices} converged on shipping the smallest "
                f"version first. Adopted: that, plus naming the cost. Dropped: extra scope.")


_TOOL_WORDS = (
    ("uptime", "uptime"),
    ("disco", "df -h"),
    ("disk", "df -h"),
    ("ram", "free -h"),
    ("memoria", "free -h"),
    ("quem sou", "whoami"),
    ("whoami", "whoami"),
    ("echo", "echo aralto"),
    ("sistema", "systeminfo"),
)


def _mock_tool_call(question: str) -> str:
    """Offline stand-in for a model that decides to call a tool."""
    low = question.lower()
    for word, cmd in _TOOL_WORDS:
        if word in low:
            return '{"tool": "shell", "arguments": {"cmd": "%s"}}' % cmd
    if "lembr" in low or "remember" in low:
        text = question.replace("!", "").strip()[:80].replace('"', "'")
        return '{"tool": "remember", "arguments": {"text": "%s"}}' % text
    return '{"tool": "agenda", "arguments": {}}'


def _question_of(text: str) -> str:
    """Best-effort: the question line inside a composed debate prompt."""
    for line in text.splitlines():
        line = line.strip()
        if line.lower().startswith("question:"):
            return line.split(":", 1)[1].strip().strip('"')
    return text.strip().splitlines()[0][:120] if text.strip() else ""


def build(config: Config) -> dict[str, Provider]:
    """Instantiate every configured provider."""
    out: dict[str, Provider] = {}
    for name, spec in config.providers.items():
        out[name] = _make(spec)
    return out


def _make(spec: ProviderConfig) -> Provider:
    if spec.kind == "mock":
        return MockProvider(spec.name)
    return OpenAICompatProvider(
        name=spec.name,
        base_url=spec.base_url,
        model=spec.model,
        api_key_env=spec.api_key_env,
        temperature=spec.temperature,
        timeout=spec.timeout,
    )
