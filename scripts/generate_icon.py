"""Generate the TeleJoin Manager Windows application icon.

The icon is drawn with the Python standard library only (no Pillow) so it can
be reproduced on any development machine:

    backend\\.venv\\Scripts\\python.exe scripts\\generate_icon.py

Output: installer/icons/app.ico (multi-size PNG-compressed ICO).
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

SIZES = (16, 24, 32, 48, 64, 128, 256)

# White paper plane over a blue rounded square.
PLANE_MAIN = (
    (0.16, 0.50),
    (0.84, 0.16),
    (0.56, 0.86),
    (0.45, 0.60),
)
PLANE_FOLD = (
    (0.45, 0.60),
    (0.84, 0.16),
    (0.56, 0.86),
)


def _inside_rounded_rect(x: float, y: float, size: float, radius: float) -> bool:
    if x < 0 or y < 0 or x > size or y > size:
        return False
    cx = min(max(x, radius), size - radius)
    cy = min(max(y, radius), size - radius)
    dx = x - cx
    dy = y - cy
    return dx * dx + dy * dy <= radius * radius


def _inside_polygon(x: float, y: float, points: tuple[tuple[float, float], ...]) -> bool:
    inside = False
    count = len(points)
    j = count - 1
    for i in range(count):
        xi, yi = points[i]
        xj, yj = points[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def _sample(u: float, v: float) -> tuple[int, int, int, int]:
    if not _inside_rounded_rect(u, v, 1.0, 0.22):
        return (0, 0, 0, 0)
    if _inside_polygon(u, v, PLANE_FOLD):
        return (219, 234, 254, 255)
    if _inside_polygon(u, v, PLANE_MAIN):
        return (255, 255, 255, 255)
    t = min(max((u + v) / 2.0, 0.0), 1.0)
    red = round(14 + (29 - 14) * t)
    green = round(165 + (78 - 165) * t)
    blue = round(233 + (216 - 233) * t)
    return (red, green, blue, 255)


def _render(size: int) -> bytes:
    supersample = 4 if size <= 64 else 2
    samples = size * supersample
    pixels = bytearray(size * size * 4)
    for py in range(size):
        for px in range(size):
            total_r = total_g = total_b = total_a = 0
            for sy in range(supersample):
                v = (py * supersample + sy + 0.5) / samples
                for sx in range(supersample):
                    u = (px * supersample + sx + 0.5) / samples
                    r, g, b, a = _sample(u, v)
                    total_r += r * a
                    total_g += g * a
                    total_b += b * a
                    total_a += a
            count = supersample * supersample
            if total_a:
                alpha = total_a // count
                pixels[(py * size + px) * 4 : (py * size + px) * 4 + 4] = bytes(
                    (
                        total_r // total_a,
                        total_g // total_a,
                        total_b // total_a,
                        alpha,
                    )
                )
            else:
                pixels[(py * size + px) * 4 : (py * size + px) * 4 + 4] = b"\x00\x00\x00\x00"
    return bytes(pixels)


def _png(size: int, pixels: bytes) -> bytes:
    def chunk(kind: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + kind
            + payload
            + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
        )

    raw = bytearray()
    stride = size * 4
    for row in range(size):
        raw.append(0)  # PNG filter: None
        raw.extend(pixels[row * stride : (row + 1) * stride])
    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + chunk(b"IEND", b"")
    )


def build_ico(sizes: tuple[int, ...] = SIZES) -> bytes:
    images = [_png(size, _render(size)) for size in sizes]
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries = bytearray()
    for size, data in zip(sizes, images):
        dimension = 0 if size >= 256 else size
        entries.extend(
            struct.pack(
                "<BBBBHHII",
                dimension,
                dimension,
                0,
                0,
                1,
                32,
                len(data),
                offset,
            )
        )
        offset += len(data)
    return header + bytes(entries) + b"".join(images)


def main() -> int:
    repo_root = Path(__file__).resolve().parents[1]
    target = repo_root / "installer" / "icons" / "app.ico"
    target.parent.mkdir(parents=True, exist_ok=True)
    data = build_ico()
    target.write_bytes(data)
    print(f"Wrote {target} ({len(data)} bytes, sizes: {', '.join(str(s) for s in SIZES)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
