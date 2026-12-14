"""Render the README demo GIF from the real CLI output.

Each scene types a command, then shows what ``eurofin`` actually prints for it (colours
included), captured in-process. Run it again whenever the CLI output changes:

    uv run python scripts/make_demo_gif.py                    # writes docs/assets/demo.gif
    uv run python scripts/make_demo_gif.py --set registries   # docs/assets/registries.gif

Needs network access (or a warm cache) and a monospace font with box-drawing characters
(DejaVu Sans Mono by default, ``--font`` to change it).
"""

from __future__ import annotations

import argparse
import contextlib
import io
import shlex
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont
from rich.console import Console
from rich.style import Style
from rich.terminal_theme import MONOKAI
from rich.text import Text

import eurofin.cli as cli

SETS = {
    # listed groups: one statement, a comparison across countries, the data check
    "demo": [
        "eurofin show inditex",
        "eurofin compare vinci inditex stellantis --metric net_margin",
        "eurofin check lvmh",
    ],
    # unlisted companies from the national registries
    "registries": [
        "eurofin show DK:54562519",
        "eurofin screen EE -n 8",
        "eurofin show BE:0403170701",
    ],
}
COLUMNS, ROWS = 84, 22
FONT_SIZE, PAD, BAR = 16, 18, 34
BACKGROUND, FOREGROUND, PROMPT = (30, 30, 46), (220, 220, 220), (137, 180, 250)
TYPE_MS, HOLD_MS = 45, 4200

ROOT = Path(__file__).resolve().parents[1]
FONT_DIR = (
    Path("C:/Windows/Fonts")
    if Path("C:/Windows/Fonts").exists()
    else Path("/usr/share/fonts/truetype/dejavu")
)


def capture(command: str) -> Text:
    """Run a CLI command in-process and return its coloured output."""
    buffer = io.StringIO()
    console = Console(file=buffer, width=COLUMNS, force_terminal=True, color_system="truecolor")
    console.status = lambda *a, **k: contextlib.nullcontext()  # type: ignore[method-assign]
    cli.out = cli.err = console
    with contextlib.suppress(SystemExit):
        cli.app(shlex.split(command)[1:], standalone_mode=False)
    return Text.from_ansi(buffer.getvalue().rstrip("\n"))


class Renderer:
    def __init__(self, font_path: Path, bold_path: Path) -> None:
        self.font = ImageFont.truetype(str(font_path), FONT_SIZE)
        self.bold = ImageFont.truetype(str(bold_path), FONT_SIZE)
        self.cw = self.font.getlength("M")
        ascent, descent = self.font.getmetrics()
        self.lh = ascent + descent  # box-drawing characters must touch between rows
        self.size = (int(COLUMNS * self.cw) + 2 * PAD, BAR + ROWS * self.lh + PAD)
        self.console = Console(width=COLUMNS, force_terminal=True, color_system="truecolor")

    def frame(self, lines: list[Text]) -> Image.Image:
        image = Image.new("RGB", self.size, BACKGROUND)
        draw = ImageDraw.Draw(image)
        for i, colour in enumerate([(243, 139, 168), (249, 226, 175), (166, 227, 161)]):
            x = PAD + i * 22
            draw.ellipse((x, 12, x + 12, 24), fill=colour)
        for row, line in enumerate(lines[-ROWS:]):
            x, y = PAD, BAR + row * self.lh
            for segment in line.render(self.console):
                if not segment.text or segment.control:
                    continue
                font, colour = self._style(segment.style)
                draw.text((x, y), segment.text, font=font, fill=colour)
                x += self.cw * len(segment.text)
        return image

    def _style(self, style: Style | None) -> tuple[Any, tuple[int, int, int]]:
        colour = FOREGROUND
        if style and style.color:
            colour = tuple(style.color.get_truecolor(MONOKAI))  # type: ignore[assignment]
        if style and style.dim:
            colour = tuple((c + b) // 2 for c, b in zip(colour, BACKGROUND, strict=True))  # type: ignore[assignment]
        return (self.bold if style and style.bold else self.font), colour


def frames(renderer: Renderer, scenes: list[str]) -> Iterator[tuple[Image.Image, int]]:
    for command in scenes:
        output = capture(command).split("\n", allow_blank=True)
        prompt = Text("$ ", style=Style(color="rgb({},{},{})".format(*PROMPT), bold=True))
        for n in range(0, len(command) + 1, 2):
            yield renderer.frame([prompt + Text(command[:n] + "▌")]), TYPE_MS
        yield renderer.frame([prompt + Text(command)]), 500
        yield renderer.frame([prompt + Text(command), *output]), HOLD_MS


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--font", type=Path, default=FONT_DIR / "DejaVuSansMono.ttf")
    parser.add_argument("--bold-font", type=Path, default=FONT_DIR / "DejaVuSansMono-Bold.ttf")
    parser.add_argument("--set", choices=sorted(SETS), default="demo", help="which scenes to record")
    parser.add_argument("--out", type=Path, help="default: docs/assets/<set>.gif")
    args = parser.parse_args()
    out = args.out or ROOT / "docs" / "assets" / f"{args.set}.gif"

    images, durations = zip(*frames(Renderer(args.font, args.bold_font), SETS[args.set]), strict=True)
    # one palette for every frame, taken from the full-output frames, so colours never flicker
    held = [image for image, ms in zip(images, durations, strict=True) if ms == HOLD_MS]
    sheet = Image.new("RGB", (held[0].width, held[0].height * len(held)))
    for i, image in enumerate(held):
        sheet.paste(image, (0, i * image.height))
    reference = sheet.quantize(colors=64, method=Image.Quantize.MEDIANCUT)
    palette = [image.quantize(palette=reference, dither=Image.Dither.NONE) for image in images]
    out.parent.mkdir(parents=True, exist_ok=True)
    palette[0].save(
        out, save_all=True, append_images=palette[1:], duration=list(durations), loop=0, optimize=True
    )
    print(f"{out} ({out.stat().st_size / 1024:.0f} KB, {len(images)} frames)")


if __name__ == "__main__":
    main()
