# ARALTO

A personal assistant that runs on your own machine or on a VPS. One memory, several models,
and the option to make them argue before it answers.

ARALTO is a small Python project (standard library only) that puts four things
in one place:

* a **single memory** in SQLite, shared by every channel;
* a **router** that decides how a message gets answered: one model, a panel of
  models with a judge, or a tool call;
* **tools** that act on the machine, with a hard allowlist for anything that
  runs a command;
* **channels** — a CLI and a local HTTP page — on top of the same assistant.

This repository is the **open-source base** of ARALTO: a clean, self-contained
implementation, not a copy of anyone's personal setup. The demo runs on offline
mock providers, so the whole flow is visible with no model and no key.

It talks to any OpenAI-compatible endpoint: a local `llama.cpp` server, Ollama,
vLLM, LM Studio, or a hosted API. No key is stored in the repository, and no
key is needed to run the demo.

```
$ python -m aralto --offline demo
=== 1. one memory, written once ===============================
[2026-12-30 14:10] message/user: reunião com o fornecedor na quinta às 15h
  ^ a message written in another channel, found by the same memory
[2026-12-30 14:10] fact: prefere respostas curtas, sem enfeite
  ^ a fact, kept once and recalled by meaning

=== 3. several models and a judge for a decision ==============
route: debate (decision words (2))
  alpha: Recommendation (alpha): do the smallest version that ships this week...
  beta: Counterpoint (beta): before touching it, write down what breaks...
  gamma: Checklist (gamma): 1) backup and restore once, 2) migrate a copy...
  judge: Decision: the panel (alpha, beta, gamma) converged on ...
```


## Run it on a VPS

ARALTO is plain Python with no dependencies, so it runs the same on any Linux VPS
(Ubuntu, Debian and similar) as on a home computer. Copy the repository, point
it at a model endpoint (a hosted API, or `llama.cpp`/Ollama on the same server),
and start it as a service, for example with `systemd`. Keep the HTTP page on
`127.0.0.1` and reach it through an SSH tunnel or a reverse proxy with HTTPS,
so it is never open to the internet without protection.

## How a message is answered

```
                 ┌──────────────────────────────────────────────┐
  CLI / HTTP ──▶ │ router                                        │
                 │   chat   → one model, memory as context       │
                 │   debate → N models, then a judge             │
                 │   tools  → model picks a tool, loop until done│
                 └───────────────┬──────────────────────────────┘
                                 │
              ┌──────────────────┼───────────────────┐
              ▼                  ▼                   ▼
        providers           memory (SQLite)      tools
   (OpenAI-compatible)    messages · facts    shell · reminders
                          events · FTS index  calendar · home · phone
                                              files · email
```

The router is a scored rule set (`aralto/router.py`), not a model call, so it
costs nothing and can be tested. You can override it on any message: `!` for
tools, `?debate` and `?chat` for the other two.

## What is in here

| Piece | File | What it does |
| --- | --- | --- |
| Router | `aralto/router.py` | Picks chat, debate or tools from the message |
| Debate | `aralto/debate.py` | N models answer, critique each other, a judge decides with `DECISION / ADOPTED / DROPPED` |
| Memory | `aralto/memory.py` | SQLite + FTS5: messages per session, durable facts, events, `recall()` |
| Tools | `aralto/tools.py` | shell (allowlist), remember/recall, reminders, agenda (.ics), home bridge, phone over adb, file read, email |
| Media | `aralto/media.py` | photo, audio, video and documents to text: metadata, local tools, or a vision model |
| Voice | `aralto/voice.py` | speech out and in through a local command you configure |
| Subagents | `aralto/subagents.py` | the same assistant on separate sessions, run in parallel, then judged |
| Channels | `aralto/server.py`, `web/index.html` | HTTP JSON API plus a one-page chat UI |
| CLI | `aralto/__main__.py` | `chat`, `ask`, `debate`, `memory`, `agenda`, `tools`, `media`, `agents`, `serve`, `demo` |

## Quickstart

Python 3.10 or newer. No dependencies.

```bash
git clone https://github.com/nicolasquestz/aralto
cd aralto

python3 -m aralto --offline demo          # walkthrough, no model needed
python3 -m aralto --offline chat          # talk to it with mock providers
python3 -m unittest discover -s tests -t .   # 38 tests
```

## Connect real models

Run any OpenAI-compatible server, then point the providers at it:

```bash
# llama.cpp
llama-server -m model.gguf --port 8080

# or Ollama
ollama serve            # then use http://127.0.0.1:11434/v1
```

```jsonc
// aralto.json
{
  "providers": [
    {"name": "alpha", "base_url": "http://127.0.0.1:8080/v1", "model": "local-model"},
    {"name": "beta",  "base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5:7b"},
    {"name": "gamma", "base_url": "http://127.0.0.1:8080/v1", "model": "local-model"},
    {"name": "judge", "base_url": "http://127.0.0.1:8080/v1", "model": "local-model"}
  ],
  "judge": "judge",
  "debate_providers": ["alpha", "beta", "gamma"],
  "chat_provider": "alpha"
}
```

For a hosted endpoint, add `"api_key_env": "MY_KEY_VAR"`: the key is read from
the environment at call time, never from the file.

## Memory

One SQLite file (`~/.aralto/aralto.db` by default) holds the conversation per
session, durable facts, and scheduled events. Full-text search (FTS5) is the
retrieval path; the query is sanitized into quoted terms so user text can never
be read as search syntax.

```bash
python3 -m aralto memory remember "prefere respostas curtas" --topic preference
python3 -m aralto memory recall "respostas curtas"
python3 -m aralto agenda
```

Channels share it: a note written from the phone session is recalled from the
CLI, which is what makes it *one* memory instead of one per chat.

## Tools

`aralto tools` lists them. Two rules matter:

* `shell` runs only commands whose prefix is in `shell_allow`. Anything else is
  refused before a process starts, and the refusal is returned to the model as
  data, not raised as an exception.
* `read_file` resolves the path and refuses anything outside the configured
  workspace.

| Tool | Needs |
| --- | --- |
| `shell` | nothing; the allowlist is in the config |
| `remember`, `recall` | nothing |
| `remind`, `agenda` | nothing; calendar reads a local `.ics` file |
| `home` | `home_api`: a local HTTP bridge with `POST /switch {device, action}` |
| `phone` | `adb` with the device authorised |
| `email_send` | `smtp_host` plus the user/password environment variables |

## Media

`python3 -m aralto media foto.jpg` returns text for a photo, audio, video or
document. It uses the cheapest layer that works: file metadata, then a local
tool (`pdftotext`, `ffprobe`, a whisper command), then a vision model if
`vision_provider` is set. Without those, it still says what the file is — it
does not pretend to have seen it.

## Voice

Voice is configuration, not a dependency:

```jsonc
{"voice": {"tts_cmd": "piper -m pt_BR-faber-medium.onnx -f {output}",
           "stt_cmd": "whisper-cli -f {input} -otxt"}}
```

`aralto.voice.available()` reports what is missing before a conversation needs
it.

## Subagents

`python3 -m aralto agents "devo migrar o banco?"` runs the same assistant on
three separate sessions (risk, cost, simplest alternative) in parallel, then
hands the three reports to the judge. Each worker has its own memory session,
so a long sub-task cannot pollute the main conversation.

## Channels

```bash
python3 -m aralto serve --port 8765     # http://127.0.0.1:8765
curl -s localhost:8765/api/chat -H 'Content-Type: application/json' \
     -d '{"message": "!df -h", "session": "phone"}'
```

The page in `web/index.html` is the same API with a text box; it is served by
the same process and shares the memory.

## Tests

```bash
python3 -m unittest discover -s tests -t .
```

38 tests covering the router rules, the debate transcript, memory and FTS,
the shell allowlist, reminders, path containment, media inspection, the tool
loop and the subagent fan-out. They run with the offline providers, so they
need no model and no network.

## What this is not

* Not a hosted product: there is no server to sign up for, and nothing leaves
  the machine unless you configure a provider that is not local.
* Not a framework for building assistants: it is one assistant, small enough to
  read in an afternoon.
* The mock providers are a stand-in so the flow can be run and tested without a
  model. They do not reason; they answer from templates, and the demo says so.

## License

MIT. See `LICENSE`.
