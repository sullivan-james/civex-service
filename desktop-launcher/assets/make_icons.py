"""Draws the desktop app's icon and writes it in each OS's format.

    uv run --no-project --with pillow python desktop-launcher/assets/make_icons.py

The Civex app icon (brand/civex-app-icon.svg): the open ring holding a green
record, light on the dark rounded square. Drawn from shapes in that file's
geometry (a 512 square; the mark at 3.2x, offset 111.9, 96) so it comes out
the same anywhere. Writes civex.png (1024 px), civex.ico (Windows) and
civex.icns (macOS) beside this file.
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
SIZE = 1024
INK = (20, 32, 43, 255)  # #14202B
PAPER = (245, 245, 240, 255)  # #F5F5F0
GREEN = (31, 138, 112, 255)  # #1F8A70


def _ring(
    cx: float, cy: float, radius: float, half: float
) -> list[tuple[float, float]]:
    """The open ring as one outline: from 45 to 315 degrees (clockwise, y
    down), round at both ends, as the SVG's arc with stroke-linecap round."""

    def point(theta: float, r: float) -> tuple[float, float]:
        return cx + r * math.cos(theta), cy + r * math.sin(theta)

    def cap(theta: float, forward: bool) -> list[tuple[float, float]]:
        ex, ey = point(theta, radius)
        u = (math.cos(theta), math.sin(theta))
        t = (-math.sin(theta), math.cos(theta))
        out = []
        for k in range(65):
            phi = math.pi * k / 64
            if forward:  # outer edge, round the end, to the inner edge
                d = (
                    math.cos(phi) * u[0] + math.sin(phi) * t[0],
                    math.cos(phi) * u[1] + math.sin(phi) * t[1],
                )
            else:  # inner edge, round the start, to the outer edge
                d = (
                    -math.cos(phi) * u[0] - math.sin(phi) * t[0],
                    -math.cos(phi) * u[1] - math.sin(phi) * t[1],
                )
            out.append((ex + half * d[0], ey + half * d[1]))
        return out

    start, end, steps = math.radians(45), math.radians(315), 720
    angles = [start + (end - start) * k / steps for k in range(steps + 1)]
    outline = [point(a, radius + half) for a in angles]
    outline += cap(end, True)
    outline += [point(a, radius - half) for a in reversed(angles)]
    outline += cap(start, False)
    return outline


def draw() -> Image.Image:
    # Drawn 4x larger and scaled down, for smooth edges.
    big = SIZE * 4
    image = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    pen = ImageDraw.Draw(image)
    margin = big // 10  # macOS icons leave a margin round the square
    side = big - 2 * margin
    unit = side / 512  # one unit of the 512 design

    def at(x: float, y: float) -> tuple[float, float]:
        return margin + x * unit, margin + y * unit

    pen.rounded_rectangle(
        (margin, margin, big - margin, big - margin), radius=113 * unit, fill=INK
    )
    # The mark: centre (50, 50) of a 100 box, at 3.2x from (111.9, 96).
    cx, cy = at(111.9 + 50 * 3.2, 96 + 50 * 3.2)
    radius, width = 34 * 3.2 * unit, 16 * 3.2 * unit
    pen.polygon(_ring(cx, cy, radius, width / 2), fill=PAPER)
    dot = 10 * 3.2 * unit
    pen.ellipse((cx - dot, cy - dot, cx + dot, cy + dot), fill=GREEN)
    return image.resize((SIZE, SIZE), Image.LANCZOS)


def main() -> None:
    icon = draw()
    icon.save(HERE / "civex.png")
    icon.save(
        HERE / "civex.ico",
        sizes=[
            (16, 16),
            (24, 24),
            (32, 32),
            (48, 48),
            (64, 64),
            (128, 128),
            (256, 256),
        ],
    )
    icon.save(HERE / "civex.icns")
    print(f"wrote civex.png, civex.ico and civex.icns in {HERE}")


if __name__ == "__main__":
    main()
