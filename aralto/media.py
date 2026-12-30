"""Media: photo, audio, video and files turned into something a model can read.

Three layers, cheapest first:

1. metadata that needs nothing installed (size, PNG/JPEG dimensions);
2. a local tool if it is there (`pdftotext`, `ffprobe`, a whisper command);
3. a vision model, if one is configured, for images and video frames.

`describe()` returns text, so the rest of the assistant treats a photo the same
way it treats a sentence.
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path
from dataclasses import dataclass

from .config import Config
from .providers import Provider

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".heic"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".ogg", ".opus", ".flac"}
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".avi"}
DOC_EXT = {".txt", ".md", ".csv", ".json", ".log", ".pdf", ".eml"}


@dataclass
class MediaInfo:
    path: str
    kind: str
    summary: str
    detail: str = ""


def kind_of(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    if ext in IMAGE_EXT:
        return "image"
    if ext in AUDIO_EXT:
        return "audio"
    if ext in VIDEO_EXT:
        return "video"
    if ext in DOC_EXT:
        return "document"
    return "unknown"


def image_size(path: str) -> tuple[int, int] | None:
    """PNG and JPEG dimensions with the standard library only."""
    with open(path, "rb") as fh:
        head = fh.read(32)
        if head.startswith(b"\x89PNG\r\n\x1a\n"):
            width, height = struct.unpack(">II", head[16:24])
            return int(width), int(height)
        if head.startswith(b"\xff\xd8"):
            fh.seek(2)
            while True:
                marker = fh.read(2)
                if len(marker) < 2 or marker[0] != 0xFF:
                    return None
                if marker[1] in (0xC0, 0xC1, 0xC2):
                    fh.read(3)
                    height, width = struct.unpack(">HH", fh.read(4))
                    return int(width), int(height)
                length = struct.unpack(">H", fh.read(2))[0]
                fh.seek(length - 2, os.SEEK_CUR)
    return None


def _human(size: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.0f}{unit}"
        size /= 1024
    return f"{size:.1f}TB"


def inspect(path: str) -> MediaInfo:
    path = os.path.expanduser(path)
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    kind = kind_of(path)
    size = _human(os.path.getsize(path))
    name = os.path.basename(path)
    if kind == "image":
        dims = image_size(path)
        shape = f"{dims[0]}x{dims[1]}" if dims else "unknown size"
        return MediaInfo(path, kind, f"image {name} ({shape}, {size})")
    if kind == "video":
        return MediaInfo(path, kind, f"video {name} ({size})", probe_video(path))
    if kind == "audio":
        return MediaInfo(path, kind, f"audio {name} ({size})")
    if kind == "document":
        return MediaInfo(path, kind, f"document {name} ({size})")
    return MediaInfo(path, kind, f"file {name} ({size})")


def probe_video(path: str) -> str:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return ""
    try:
        done = subprocess.run(
            [ffprobe, "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", path],
            capture_output=True, text=True, timeout=20,
        )
        data = json.loads(done.stdout or "{}")
    except (subprocess.SubprocessError, json.JSONDecodeError):
        return ""
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), {})
    seconds = float(data.get("format", {}).get("duration", 0) or 0)
    return f"{video.get('width', '?')}x{video.get('height', '?')}, {seconds:.1f}s"


def transcribe(path: str, config: Config) -> str:
    """Speech to text with the configured local command (whisper.cpp, faster-whisper)."""
    template = config.media.get("stt_cmd") or config.voice.get("stt_cmd")
    if not template:
        return ""
    cmd = template.format(input=path).split()
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    except (subprocess.SubprocessError, FileNotFoundError):
        return ""
    return done.stdout.strip()


def frame(path: str, at: float = 1.0) -> str | None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return None
    handle, out = tempfile.mkstemp(prefix="aralto-frame-", suffix=".png")
    os.close(handle)
    try:
        subprocess.run([ffmpeg, "-y", "-ss", str(at), "-i", path, "-frames:v", "1", out],
                       capture_output=True, timeout=60)
    except subprocess.SubprocessError:
        return None
    return out if Path(out).exists() else None


def describe(path: str, config: Config, vision: Provider | None = None) -> str:
    """One call that does the right thing for the file type."""
    info = inspect(path)
    if info.kind == "document":
        if path.lower().endswith(".pdf"):
            return _pdf_text(path) or f"{info.summary} (no text extractor available)"
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read(4000)
    if info.kind == "audio":
        text = transcribe(path, config)
        return f"{info.summary}\ntranscript: {text}" if text else f"{info.summary} (no transcriber configured)"
    if info.kind == "image":
        if vision:
            return f"{info.summary}\n{_vision(path, vision)}"
        return info.summary
    if info.kind == "video":
        still = frame(path)
        if still and vision:
            try:
                return f"{info.summary}\nframe at 1s: {_vision(still, vision)}"
            finally:
                os.unlink(still)
        return info.summary or f"video {os.path.basename(path)}"
    return info.summary


def _pdf_text(path: str) -> str:
    pdftotext = shutil.which("pdftotext")
    if not pdftotext:
        return ""
    try:
        done = subprocess.run([pdftotext, path, "-"], capture_output=True, text=True, timeout=60)
    except subprocess.SubprocessError:
        return ""
    return done.stdout.strip()[:4000]


def _vision(path: str, provider: Provider) -> str:
    with open(path, "rb") as fh:
        encoded = base64.b64encode(fh.read()).decode()
    ext = os.path.splitext(path)[1].lstrip(".").lower() or "jpeg"
    messages = [{
        "role": "user",
        "content": [
            {"type": "text", "text": "Describe this image in one short paragraph, in the user's language."},
            {"type": "image_url", "image_url": {"url": f"data:image/{ext};base64,{encoded}"}},
        ],
    }]
    try:
        return provider.complete(messages)
    except Exception as exc:
        return f"(vision model failed: {exc})"
