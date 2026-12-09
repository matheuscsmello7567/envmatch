"""Render docs/demo.gif from the real output of envmatch.

Run from the repository root:

    uv run --with "pillow>=11" python docs/make_demo.py

Every frame shows text produced by ``envmatch.cli.main`` itself, so the GIF cannot
drift from the actual behavior. Pillow is needed only here, never at runtime.
"""

from __future__ import annotations

import contextlib
import io
import os
import re
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from envmatch.cli import main

OUTPUT = Path(__file__).with_name("demo.gif")
WIDTH, PADDING, LINE_HEIGHT, FONT_SIZE = 860, 18, 24, 17
BACKGROUND = (24, 26, 33)
COLORS = {
    "0": (220, 223, 228),
    "31": (240, 98, 98),
    "32": (120, 200, 120),
    "33": (230, 190, 90),
    "prompt": (110, 170, 240),
}
ANSI = re.compile(r"\x1b\[(\d+)m")
MAX_LINES = 13

EXAMPLE = "DATABASE_URL=\nSECRET_KEY=\nREDIS_URL=\nDEBUG=false\n"
BROKEN = (
    "DATABASE_URL=postgres://app:hunter2@db/app\n"
    "SECRET_KEY=dev-key\nSECRET_KEY=other-key\n"
    "DEBUG=\nSENTRY_DSN=https://example.invalid/1\nexport\n"
)
FIXED = "DATABASE_URL=postgres://app:hunter2@db/app\nSECRET_KEY=dev-key\nREDIS_URL=redis://cache\nDEBUG=true\n"


class _Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


def run_envmatch(*argv: str) -> tuple[str, int]:
    buffer = _Terminal()
    with contextlib.redirect_stdout(buffer):
        code = main(list(argv))
    return buffer.getvalue(), code


def _font() -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in ("consola.ttf", "DejaVuSansMono.ttf", "Menlo.ttc"):
        with contextlib.suppress(OSError):
            return ImageFont.truetype(candidate, FONT_SIZE)
    return ImageFont.load_default()


FONT = _font()

Segment = tuple[str, tuple[int, int, int]]


def colorize(text: str) -> list[list[Segment]]:
    """Split ANSI-colored text into lines of (text, rgb) segments."""
    lines: list[list[Segment]] = []
    color = COLORS["0"]
    for raw in text.rstrip("\n").split("\n"):
        line: list[Segment] = []
        position = 0
        for match in ANSI.finditer(raw):
            if match.start() > position:
                line.append((raw[position : match.start()], color))
            color = COLORS.get(match.group(1), color)  # bold (1) keeps the color
            position = match.end()
        line.append((raw[position:], color))
        lines.append(line)
    return lines


def prompt(command: str) -> list[Segment]:
    return [("$ ", COLORS["prompt"]), (command, COLORS["0"])]


def draw(screen: list[list[Segment]]) -> Image.Image:
    height = PADDING * 2 + LINE_HEIGHT * MAX_LINES
    image = Image.new("RGB", (WIDTH, height), BACKGROUND)
    pen = ImageDraw.Draw(image)
    for row, line in enumerate(screen[-MAX_LINES:]):
        x = PADDING
        for text, color in line:
            pen.text((x, PADDING + row * LINE_HEIGHT), text, font=FONT, fill=color)
            x += int(pen.textlength(text, font=FONT))
    return image


def build_frames(chdir: Callable[[str], None]) -> tuple[list[Image.Image], list[int]]:
    frames: list[Image.Image] = []
    durations: list[int] = []
    screen: list[list[Segment]] = []

    def show(ms: int) -> None:
        frames.append(draw(screen))
        durations.append(ms)

    def type_command(command: str) -> None:
        for end in range(0, len(command) + 1, 2):
            screen.append(prompt(command[:end]))
            show(45)
            screen.pop()
        screen.append(prompt(command))
        show(350)

    def output(text: str, pause: int) -> None:
        screen.extend(colorize(text))
        show(pause)

    chdir("broken")
    type_command("cat .env.example")
    output(EXAMPLE, 1400)
    type_command("envmatch")
    text, code = run_envmatch()
    output(text, 600)
    type_command("echo $?")
    output(f"{code}\n", 2600)

    screen.clear()
    chdir("../fixed")
    type_command("envmatch   # after fixing .env")
    text, code = run_envmatch()
    output(text, 600)
    type_command("echo $?")
    output(f"{code}\n", 3200)
    return frames, durations


def main_demo() -> None:
    os.environ.pop("NO_COLOR", None)
    with tempfile.TemporaryDirectory() as workspace:
        root = Path(workspace)
        for name, env in (("broken", BROKEN), ("fixed", FIXED)):
            (root / name).mkdir()
            (root / name / ".env.example").write_text(EXAMPLE, encoding="utf-8")
            (root / name / ".env").write_text(env, encoding="utf-8")
        previous = Path.cwd()
        os.chdir(root)
        try:
            frames, durations = build_frames(os.chdir)
        finally:
            os.chdir(previous)
    frames[0].save(
        OUTPUT,
        save_all=True,
        append_images=frames[1:],
        duration=durations,
        loop=0,
        optimize=True,
    )
    print(f"wrote {OUTPUT} ({len(frames)} frames)", file=sys.stderr)


if __name__ == "__main__":
    main_demo()
