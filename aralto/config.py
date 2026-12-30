"""Configuration: providers, paths, and the limits tools are allowed to cross.

Everything has a working default so `python -m aralto demo` runs offline with
no keys. A JSON file (default `aralto.json`, or $ARALTO_CONFIG) overrides it.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, replace
from typing import Any

# Commands the shell tool may run, per platform. These are the defaults; a
# config file can replace the list, and anything not listed never runs.
SHELL_ALLOW = {
    "nt": ["dir", "where", "hostname", "systeminfo", "tasklist", "ver", "whoami", "echo"],
    "posix": ["ls", "df", "uptime", "free", "date", "uname", "whoami", "echo"],
}


def is_windows() -> bool:
    return os.name == "nt"


def default_shell_allow() -> list[str]:
    return list(SHELL_ALLOW["nt" if is_windows() else "posix"])


DEFAULTS: dict[str, Any] = {
    "db_path": "~/.aralto/aralto.db",
    "workspace": "~",
    "providers": [
        # Three cheap voices plus a judge. Any OpenAI-compatible endpoint works:
        # llama.cpp server, Ollama (/v1), vLLM, LM Studio, or a hosted API.
        {"name": "alpha", "model": "local-model", "base_url": "http://127.0.0.1:8080/v1"},
        {"name": "beta", "model": "local-model", "base_url": "http://127.0.0.1:8080/v1"},
        {"name": "gamma", "model": "local-model", "base_url": "http://127.0.0.1:8080/v1"},
        {"name": "judge", "model": "local-model", "base_url": "http://127.0.0.1:8080/v1"},
    ],
    "judge": "judge",
    "chat_provider": "alpha",
    "vision_provider": None,
    "debate_providers": ["alpha", "beta", "gamma"],
    # Tools. `shell_allow` is a hard allowlist: a command not listed here never runs.
    "shell_allow": default_shell_allow(),
    "shell_timeout": 30,
    "home_api": None,          # e.g. "http://192.168.0.10:8081" for a local device bridge
    "calendar_ics": "~/.aralto/calendar.ics",
    "email": {"smtp_host": None, "imap_host": None, "user_env": "ARALTO_EMAIL_USER",
              "password_env": "ARALTO_EMAIL_PASSWORD"},
    "media": {"whisper_cmd": None, "ffprobe": "ffprobe"},
    "voice": {"tts_cmd": None, "stt_cmd": None},
    "subagents": {"max_workers": 4},
}


@dataclass(frozen=True)
class ProviderConfig:
    name: str
    kind: str = "openai"          # "openai" (any OpenAI-compatible server) or "mock"
    base_url: str = "http://127.0.0.1:8080/v1"
    model: str = "local-model"
    api_key_env: str | None = None
    temperature: float = 0.2
    timeout: int = 120

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "ProviderConfig":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in raw.items() if k in known})


@dataclass
class Config:
    db_path: str
    workspace: str
    providers: dict[str, ProviderConfig]
    judge: str
    debate_providers: list[str]
    chat_provider: str = "alpha"
    vision_provider: str | None = None
    shell_allow: list[str] = field(default_factory=list)
    shell_timeout: int = 30
    home_api: str | None = None
    calendar_ics: str = "~/.aralto/calendar.ics"
    email: dict[str, Any] = field(default_factory=dict)
    media: dict[str, Any] = field(default_factory=dict)
    voice: dict[str, Any] = field(default_factory=dict)
    subagents: dict[str, Any] = field(default_factory=dict)

    def provider(self, name: str) -> ProviderConfig:
        try:
            return self.providers[name]
        except KeyError:
            raise KeyError(f"provider {name!r} is not configured") from None

    @property
    def db_file(self) -> str:
        return os.path.expanduser(self.db_path)

    @property
    def workspace_dir(self) -> str:
        return os.path.expanduser(self.workspace)


def _merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in over.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def load(path: str | None = None) -> Config:
    """Load configuration: defaults, then an optional JSON file, then env."""
    raw: dict[str, Any] = dict(DEFAULTS)
    path = path or os.environ.get("ARALTO_CONFIG") or "aralto.json"
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            raw = _merge(raw, json.load(fh))
    if os.environ.get("ARALTO_DB"):
        raw["db_path"] = os.environ["ARALTO_DB"]
    providers = {p["name"]: ProviderConfig.from_dict(p) for p in raw["providers"]}
    known = {f for f in Config.__dataclass_fields__}  # type: ignore[attr-defined]
    return Config(**{k: v for k, v in raw.items() if k in known and k != "providers"},
                  providers=providers)


def offline(config: Config) -> Config:
    """A copy of the config where every provider answers locally (demo/tests)."""
    providers = {
        name: replace(p, kind="mock") for name, p in config.providers.items()
    }
    return replace(config, providers=providers)
