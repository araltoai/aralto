<p align="center"><img src="assets/banner.png" alt="ARALTO" width="100%"></p>

# ARALTO

![License: All rights reserved](https://img.shields.io/badge/license-all%20rights%20reserved-black)

A personal assistant that runs on your own machine or on a VPS, on Linux or
Windows. One memory, several models, and the option to make them argue before
it answers.

ARALTO is a small Python project (standard library only) that puts four things
in one place:

* a **single memory** in SQLite, shared by every channel;
* a **router** that decides how a message gets answered: one model, a panel of
  models with a judge, or a tool call;
* **tools** that act on the machine, with a hard allowlist for anything that
  runs a command;
* **channels** — a CLI and a local HTTP page — on top of the same assistant.

This repository is the public, **source-available** base of ARALTO: a clean, self-contained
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


## Linux / VPS

Plain Python with no dependencies, so it runs the same on a laptop and on any
Linux VPS (Ubuntu, Debian and similar).

```bash
sudo apt install -y python3 git          # 3.10 or newer
git clone https://github.com/araltoai/aralto
cd aralto
python3 -m aralto --offline demo         # sanity check, no model needed
```

Point it at a model (a hosted API, or `llama.cpp`/`Ollama` on the same server)
in `aralto.json`, then keep it running with a small `systemd` unit:

```ini
# /etc/systemd/system/aralto.service
[Unit]
Description=ARALTO
After=network-online.target

[Service]
User=aralto
WorkingDirectory=/home/aralto/aralto
ExecStart=/usr/bin/python3 -m aralto serve --host 127.0.0.1 --port 8765
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

Keep the HTTP page on `127.0.0.1` and reach it through an SSH tunnel or a
reverse proxy with HTTPS, so it is never open to the internet without
protection. Memory lives in `~/.aralto/aralto.db`; back that file up and you
have backed up the assistant.

## Windows

ARALTO runs on Windows 10/11 with Python 3.10 or newer from
[python.org](https://www.python.org/downloads/windows/) (tick "Add python.exe to
PATH") or the Microsoft Store.

```powershell
py -3 --version
git clone https://github.com/araltoai/aralto
cd aralto
py -3 -m aralto --offline demo
py -3 -m unittest discover -s tests -t .
```

What is different on Windows, and why:

* **Shell allowlist.** The default is per platform, chosen at runtime: on
  Windows it is `dir`, `where`, `hostname`, `systeminfo`, `tasklist`, `ver`,
  `whoami`, `echo`; on Linux and macOS it is `ls`, `df`, `uptime`, `free`,
  `date`, `uname`, `whoami`, `echo`. Anything not on the list is refused before
  a process starts. Commands run through `cmd.exe` on Windows, so builtins like
  `dir` and `ver` work.
* **Paths** are built with `pathlib` and `tempfile`, so the database lands in
  `%USERPROFILE%\.aralto\aralto.db` and nothing writes to a hard-coded `/tmp`.
* **Optional tools stay optional**: `ffmpeg`, `ffprobe`, `pdftotext`, a speech-to-text
  build and the TTS/STT commands are used only if they are installed and
  configured. `adb` (Android platform-tools on `PATH`) is needed only for the
  `phone` tool.
* **Running it in the background**: use Task Scheduler ("At log on", program
  `py`, arguments `-3 -m aralto serve --host 127.0.0.1 --port 8765`,
  start-in the repository folder), or a wrapper such as NSSM. Keep it on
  `127.0.0.1` as on Linux.

The test suite is the same on both platforms and needs no model, no network and
no platform-specific command: `echo` is the only external program it uses.

## ARALTO in daily use

The base above is what this repository contains. The author's own ARALTO runs
on a Linux PC and adds a few pieces on top of it. They are described here, not
published, and each one was tested before being listed:

* **Pluggable brain:** the backend that answers is chosen in a config file,
  per channel (iMessage or web), with an optional fallback. Switching to
  another OpenAI-compatible API is a one-line change.
* **One intelligence:** several agents work behind it, but every answer comes
  back in a single voice, with no agent names or prefixes.
* **Internet search with tool calling:** the assistant decides when to search
  the web, search the news or read a page, and answers from the results.
* **Machine tasks:** coding and PC tasks are handed to a separate programmer
  agent, and the answer comes back in the same chat.
* **iMessage:** the owner talks to ARALTO like any contact. Photos, PDFs and
  voice notes work there too (voice notes are transcribed and answered as
  text). Other numbers are not answered.
* **Readable replies:** long answers are split into a few message bubbles, one
  paragraph or stanza each, and chat formatting marks are cleaned up first.
* **Live voice calls (Portuguese):** a real-time conversation on the phone.
  When asked for a task mid-call, it says it is on it, keeps talking, and
  tells you when the result is ready. Several tasks can run at once. It hangs
  up when you say goodbye ("tchau", "falou", "até mais") and returns to the
  chat.
* **Connected apps:** when the owner asks, it connects apps such as Gmail,
  Calendar and Drive. It reuses an account that is already connected, or sends
  an authorization link, and only says an app is connected after checking.
  Reading needs no confirmation; anything that sends, creates, changes or
  deletes waits for the owner's explicit yes.
* **Web app for the iPhone:** full screen, respects the notch and the home bar
  (safe areas), interface fully in Portuguese, sign-up closed to anyone but
  the owner. Photos, PDFs, text files and voice notes can be attached.

## Roadmap

Not ready yet, and not claimed as working:

* delivering a voice-call task result to the chat when the call ended before
  the task finished.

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
| Tools | `aralto/tools.py` | shell (per-platform allowlist), remember/recall, reminders, agenda (.ics), home bridge, phone over adb, file read, email |
| Media | `aralto/media.py` | photo, audio, video and documents to text: metadata, local tools, or a vision model |
| Voice | `aralto/voice.py` | speech out and in through a local command you configure |
| Subagents | `aralto/subagents.py` | the same assistant on separate sessions, run in parallel, then judged |
| Channels | `aralto/server.py`, `web/index.html` | HTTP JSON API plus a one-page chat UI |
| CLI | `aralto/__main__.py` | `chat`, `ask`, `debate`, `memory`, `agenda`, `tools`, `media`, `agents`, `serve`, `demo` |

## Quickstart

Python 3.10 or newer. No dependencies.

```bash
git clone https://github.com/araltoai/aralto
cd aralto

python3 -m aralto --offline demo             # walkthrough, no model needed
python3 -m aralto --offline chat             # talk to it with mock providers
python3 -m unittest discover -s tests -t .   # 45 tests
```

On Windows, `py -3` takes the place of `python3`:

```powershell
py -3 -m aralto --offline demo
py -3 -m unittest discover -s tests -t .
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
    {"name": "beta",  "base_url": "http://127.0.0.1:11434/v1", "model": "local-model-2"},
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
| `shell` | nothing; the allowlist is in the config and defaults per platform |
| `remember`, `recall` | nothing |
| `remind`, `agenda` | nothing; calendar reads a local `.ics` file |
| `home` | `home_api`: a local HTTP bridge with `POST /switch {device, action}` |
| `phone` | `adb` with the device authorised |
| `email_send` | `smtp_host` plus the user/password environment variables |

## Media

`python3 -m aralto media foto.jpg` returns text for a photo, audio, video or
document. It uses the cheapest layer that works: file metadata, then a local
tool (`pdftotext`, `ffprobe`, a speech-to-text command), then a vision model if
`vision_provider` is set. Without those, it still says what the file is — it
does not pretend to have seen it.

## Voice

Voice is configuration, not a dependency:

```jsonc
{"voice": {"tts_cmd": "my-tts --out {output}",
           "stt_cmd": "my-stt --in {input}"}}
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

45 tests covering the router rules, the debate transcript, memory and FTS,
the shell allowlist (including its platform defaults and word-boundary
matching), reminders, path containment, media inspection, the tool loop and the
subagent fan-out. They run with the offline providers, so they need no model and
no network, and the same suite passes on Linux and Windows: the workflow in
`.github/workflows/tests.yml` runs it on `ubuntu-latest` and `windows-latest`
for Python 3.10, 3.11 and 3.12.

## What this is not

* Not a hosted product: there is no server to sign up for, and nothing leaves
  the machine unless you configure a provider that is not local.
* Not a framework for building assistants: it is one assistant, small enough to
  read in an afternoon.
* The mock providers are a stand-in so the flow can be run and tested without a
  model. They do not reason; they answer from templates, and the demo says so.

## License

Source-available — all rights reserved. Copyright (c) 2026 Nicolas Conselho
dos Santos. The code is published for viewing only: copying, modifying,
distributing, selling or using it commercially, in whole or in part, requires
the author's prior written permission. "ARALTO" and "ARALTΩ" are trademarks of
the author. See [`LICENSE`](LICENSE).
