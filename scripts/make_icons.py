"""Generate the PWA icons and every Android launcher density. Standard library only.

    ./.venv/Scripts/python.exe scripts/make_icons.py

One rasteriser, one mark. The same white 'A' on black feeds web/icon-192.png,
web/icon-512.png and all five Android densities, so the Play listing icon, the
adaptive icon and the PWA icon can never drift apart.

The mark is rasterised once at 1024px and box-filtered down to each target size,
which is what gives the small densities clean edges without a font or an
image library.
"""
import struct
import zlib
from pathlib import Path

BASE = 1024
ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
RES = ROOT / "android" / "app" / "src" / "main" / "res"

DENSITIES = {"mdpi": 48, "hdpi": 72, "xhdpi": 96, "xxhdpi": 144, "xxxhdpi": 192}

# Adaptive icons are drawn on a 108dp canvas but only the inner 66dp survives the
# launcher's mask. The mark is ~0.70 x 0.62 of its own box, so at 0.62 scale it
# lands near 47 x 42dp — diagonal 63dp, just inside the 66dp circle.
FOREGROUND_SCALE = 0.62


def ink(u: float, v: float) -> bool:
    """The mark: two slanted strokes plus a crossbar, drawn as an inverted V."""
    left = abs(u - (0.5 - (v - 0.2) * 0.45)) < 0.07
    right = abs(u - (0.5 + (v - 0.2) * 0.45)) < 0.07
    bar = 0.55 < v < 0.63 and 0.32 < u < 0.68
    return (0.2 < v < 0.82 and (left or right)) or bar


def render_base():
    rows = []
    for y in range(BASE):
        v = y / BASE
        row = bytearray(BASE)
        for x in range(BASE):
            if ink(x / BASE, v):
                row[x] = 255
        rows.append(row)
    return rows


def resample(rows, size: int):
    """Box-filter the 1024px master down to `size`, averaging every source pixel."""
    step = BASE / size
    out = []
    for j in range(size):
        y0, y1 = int(j * step), max(int(j * step) + 1, int((j + 1) * step))
        line = bytearray(size)
        for i in range(size):
            x0, x1 = int(i * step), max(int(i * step) + 1, int((i + 1) * step))
            total = count = 0
            for yy in range(y0, y1):
                r = rows[yy]
                for xx in range(x0, x1):
                    total += r[xx]
                    count += 1
            line[i] = total // count
        out.append(line)
    return out


def _chunk(tag: bytes, data: bytes) -> bytes:
    return (struct.pack(">I", len(data)) + tag + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))


def write_gray(path: Path, rows, size: int):
    raw = b"".join(b"\x00" + bytes(r) for r in rows)
    png = (b"\x89PNG\r\n\x1a\n"
           + _chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 0, 0, 0, 0))
           + _chunk(b"IDAT", zlib.compress(raw, 9))
           + _chunk(b"IEND", b""))
    path.write_bytes(png)


def write_rgba(path: Path, pixels, size: int):
    raw = b"".join(b"\x00" + b"".join(bytes(p) for p in row) for row in pixels)
    png = (b"\x89PNG\r\n\x1a\n"
           + _chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
           + _chunk(b"IDAT", zlib.compress(raw, 9))
           + _chunk(b"IEND", b""))
    path.write_bytes(png)


def circle_alpha(size: int, samples: int = 4):
    """Coverage of a centred circle, supersampled so the edge is not jagged."""
    out = []
    r = size / 2.0
    c = (size - 1) / 2.0
    for y in range(size):
        row = bytearray(size)
        for x in range(size):
            hits = 0
            for sy in range(samples):
                for sx in range(samples):
                    px = x + (sx + 0.5) / samples - 0.5
                    py = y + (sy + 0.5) / samples - 0.5
                    if (px - c) ** 2 + (py - c) ** 2 <= r * r:
                        hits += 1
            row[x] = round(255 * hits / (samples * samples))
        out.append(row)
    return out


def main():
    print(f"rasterising the mark at {BASE}px ...")
    rows = render_base()

    for size in (192, 512):
        write_gray(WEB / f"icon-{size}.png", resample(rows, size), size)
        print(f"web      icon-{size}.png")

    for name, px in DENSITIES.items():
        out = RES / f"mipmap-{name}"
        out.mkdir(parents=True, exist_ok=True)

        square = resample(rows, px)
        write_gray(out / "ic_launcher.png", square, px)

        mask = circle_alpha(px)
        write_rgba(out / "ic_launcher_round.png",
                   [[(r, r, r, mask[y][x]) for x, r in enumerate(square[y])] for y in range(px)],
                   px)

        canvas_px = round(px * 108 / 48)
        side = round(canvas_px * FOREGROUND_SCALE)
        art = resample(rows, side)
        off = (canvas_px - side) // 2
        fg = [[(0, 0, 0, 0)] * canvas_px for _ in range(canvas_px)]
        for y in range(side):
            for x in range(side):
                a = art[y][x]
                if a:
                    fg[off + y][off + x] = (255, 255, 255, a)
        write_rgba(out / "ic_launcher_foreground.png", fg, canvas_px)

        print(f"{name:8} ic_launcher {px:3}px   foreground {canvas_px:3}px")

    print(f"done -> {WEB} and {RES}")


if __name__ == "__main__":
    main()
