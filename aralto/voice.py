"""Voice: speech out and speech in, through whatever is installed locally.

No cloud, no keys. The commands are configuration, so any local engine works:

    "voice": {"tts_cmd": "piper -m pt_BR-faber-medium.onnx -f {output}",
              "stt_cmd": "whisper-cli -f {input} -otxt"}

`available()` says what is missing instead of failing mid-conversation.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile

from .config import Config


def _first_word(template: str) -> str:
    return template.split()[0] if template else ""


def available(config: Config) -> dict[str, bool]:
    tts, stt = config.voice.get("tts_cmd"), config.voice.get("stt_cmd")
    return {
        "tts": bool(tts) and shutil.which(_first_word(tts)) is not None,
        "stt": bool(stt) and shutil.which(_first_word(stt)) is not None,
    }


def synthesize(text: str, config: Config) -> str:
    """Speak `text` and return the path of the audio file it produced."""
    template = config.voice.get("tts_cmd")
    if not template:
        raise RuntimeError("voice.tts_cmd is not configured")
    if shutil.which(_first_word(template)) is None:
        raise RuntimeError(f"{_first_word(template)} is not installed")
    output = os.path.join(tempfile.gettempdir(), f"aralto-{os.getpid()}.wav")
    cmd = template.format(output=output, text=text).split()
    if "{text}" not in template:
        cmd = cmd + [text]
    subprocess.run(cmd, check=True, timeout=120, capture_output=True)
    return output


def transcribe(path: str, config: Config) -> str:
    template = config.voice.get("stt_cmd")
    if not template:
        raise RuntimeError("voice.stt_cmd is not configured")
    if shutil.which(_first_word(template)) is None:
        raise RuntimeError(f"{_first_word(template)} is not installed")
    cmd = template.format(input=path).split()
    done = subprocess.run(cmd, check=True, timeout=600, capture_output=True, text=True)
    return done.stdout.strip()
