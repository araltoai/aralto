#!/usr/bin/env python3
"""Render the demo and the test run into the screenshots and the short video.

Everything here is drawn from real command output: the script runs the commands,
captures stdout, and paints it. Nothing is retyped by hand.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "assets")
FRAMES = os.path.join(tempfile.mkdtemp(prefix="aralto-frames-"))
W, H = 1280, 720
BG = (13, 17, 23)
BAR = (22, 27, 34)
INK = (230, 237, 243)
DIM = (139, 148, 158)
ACCENT = (126, 231, 135)
FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/TTF/DejaVuSansMono.ttf",
    "C:/Windows/Fonts/consola.ttf",
)
BOLD_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSansMono-Bold.ttf",
    "C:/Windows/Fonts/consolab.ttf",
)


def _font(candidates: tuple[str, ...]) -> str:
    for path in candidates:
        if os.path.exists(path):
            return path
    raise SystemExit("no monospace font found; edit FONT_CANDIDATES in scripts/render_demo.py")


FONT = _font(FONT_CANDIDATES)
BOLD = _font(BOLD_CANDIDATES)


def run(args: list[str], env: dict[str, str] | None = None) -> list[str]:
    proc = subprocess.run(args, cwd=ROOT, capture_output=True, text=True,
                          env={**os.environ, **(env or {})})
    text = proc.stdout + proc.stderr
    return [line.rstrip() for line in text.splitlines()]


def colour_for(line: str) -> tuple[int, int, int]:
    if line.startswith("==="):
        return ACCENT
    if line.strip().startswith(("route:", "judge:", "tool ")):
        return (121, 192, 255)
    if line.strip().startswith("^"):
        return DIM
    if line.startswith(("OK", "Ran ", "PASS", "FALHA")):
        return ACCENT
    return INK


BODY = ImageFont.truetype(FONT, 16)
LINE_HEIGHT = 24
PAD_X = 26
MAX_WIDTH = W - 2 * PAD_X
VISIBLE = (H - 44 - 34) // LINE_HEIGHT


def wrap(line: str) -> list[str]:
    """Hard-wrap a line to the frame, keeping continuation lines indented."""
    if not line:
        return [""]
    out, current = [], ""
    for word in line.split(" "):
        candidate = f"{current} {word}".strip()
        if BODY.getlength(candidate) <= MAX_WIDTH:
            current = candidate
            continue
        if current:
            out.append(current)
        while BODY.getlength(word) > MAX_WIDTH:
            cut = len(word)
            while cut > 1 and BODY.getlength(word[:cut]) > MAX_WIDTH:
                cut -= 1
            out.append(word[:cut])
            word = word[cut:]
        current = word
    out.append(current)
    return out


def draw_screen(lines: list[str], title: str, footer: str = "", head: bool = False) -> Image.Image:
    image = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(image)
    draw.rectangle([0, 0, W, 44], fill=BAR)
    for i, colour in enumerate(((255, 95, 86), (255, 189, 46), (39, 201, 63))):
        draw.ellipse([18 + i * 22, 16, 30 + i * 22, 28], fill=colour)
    draw.text((100, 14), title, font=ImageFont.truetype(BOLD, 16), fill=DIM)

    wrapped: list[tuple[str, tuple[int, int, int]]] = []
    for line in lines:
        for piece in wrap(line):
            wrapped.append((piece, colour_for(line)))
    shown = wrapped[:VISIBLE] if head else wrapped[-VISIBLE:]
    y = 58
    for text, colour in shown:
        draw.text((PAD_X, y), text, font=BODY, fill=colour)
        y += LINE_HEIGHT
    if footer:
        draw.text((PAD_X, H - 30), footer, font=ImageFont.truetype(FONT, 14), fill=DIM)
    return image


def main() -> int:
    os.makedirs(ASSETS, exist_ok=True)
    os.makedirs(FRAMES, exist_ok=True)
    for old in os.listdir(FRAMES):
        os.unlink(os.path.join(FRAMES, old))

    demo = run([sys.executable, "-m", "aralto", "--offline", "demo"],
               env={"PYTHONPATH": ROOT})
    tests = run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."],
                env={"PYTHONPATH": ROOT})
    tools = run([sys.executable, "-m", "aralto", "--offline", "tools"],
                env={"PYTHONPATH": ROOT})

    # Static screenshots: one composed frame each.
    draw_screen(demo, "aralto — demo (offline providers)",
                "python3 -m aralto --offline demo", head=True) \
        .save(os.path.join(ASSETS, "screenshot-demo.png"))
    draw_screen(tests + ["", "$ python3 -m aralto tools"] + tools, "aralto — test suite",
                "python3 -m unittest discover -s tests -t .", head=True) \
        .save(os.path.join(ASSETS, "screenshot-tests.png"))

    # Video: reveal the real output line by line, hold, then a closing card.
    script = (["$ python3 -m aralto --offline demo"] + demo
              + ["", "$ python3 -m unittest discover -s tests -t ."] + tests[-4:]
              + ["", "$ python3 -m aralto tools"] + tools[:6])
    index = 0
    for line_no in range(1, len(script) + 1):
        frame = draw_screen(script[:line_no], "aralto", "github.com/nicolasquestz/aralto")
        for _ in range(3):
            frame.save(os.path.join(FRAMES, f"{index:04d}.png"))
            index += 1
    final = draw_screen(script, "aralto", "github.com/nicolasquestz/aralto")
    for _ in range(20):
        final.save(os.path.join(FRAMES, f"{index:04d}.png"))
        index += 1

    out = os.path.join(ASSETS, "demo.mp4")
    subprocess.run([
        "ffmpeg", "-y", "-loglevel", "error", "-framerate", "10",
        "-i", os.path.join(FRAMES, "%04d.png"),
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "24",
        "-movflags", "+faststart", out,
    ], check=True)
    print(f"frames: {index}")
    print(f"video:  {out} ({os.path.getsize(out) // 1024} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
