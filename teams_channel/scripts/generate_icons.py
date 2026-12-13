"""Genera los íconos de la app de Teams sin dependencias (PNG con zlib): color 192×192 y outline 32×32.

Uso: python scripts/generate_icons.py   (escribe appPackage/color.png y appPackage/outline.png)
Requisitos de Teams: color a todo color 192×192; outline blanco sobre fondo transparente 32×32.
"""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "appPackage"


def _png(path: Path, size: int, pixel) -> None:
    rows = bytearray()
    for y in range(size):
        rows.append(0)  # filtro: none
        for x in range(size):
            rows.extend(pixel(x + 0.5, y + 0.5, size))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)  # RGBA 8 bits
    data = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(rows), 9))
        + chunk(b"IEND", b"")
    )
    path.write_bytes(data)


def _cover(d: float, edge: float) -> float:
    """Antialias simple: 1 dentro, 0 fuera, rampa de 1 px en el borde."""
    return max(0.0, min(1.0, edge - d + 0.5))


def _planet(x: float, y: float, s: int) -> tuple[float, float]:
    """(cobertura del planeta, cobertura del anillo) en coordenadas normalizadas al tamaño."""
    cx = cy = s / 2
    dx, dy = x - cx, y - cy
    planet = _cover(math.hypot(dx, dy), s * 0.22)
    # anillo: elipse inclinada
    a = math.radians(-20)
    rx, ry = dx * math.cos(a) - dy * math.sin(a), dx * math.sin(a) + dy * math.cos(a)
    e = math.hypot(rx / (s * 0.40), ry / (s * 0.12))
    ring = _cover(abs(e - 1) * s * 0.12, s * 0.025)
    if ry < 0 and planet > 0:  # la parte trasera del anillo queda detrás del planeta
        ring *= 1 - planet
    return planet, ring


def color_pixel(x: float, y: float, s: int) -> bytes:
    planet, ring = _planet(x, y, s)
    bg = (11, 31, 58)  # #0B1F3A
    star = _cover(math.hypot(x - s * 0.80, y - s * 0.20), s * 0.025)
    r, g, b = bg
    for (cr, cg, cb), k in (((255, 196, 61), planet), ((120, 200, 255), ring), ((255, 255, 255), star)):
        r, g, b = r + (cr - r) * k, g + (cg - g) * k, b + (cb - b) * k
    return bytes((int(r), int(g), int(b), 255))


def outline_pixel(x: float, y: float, s: int) -> bytes:
    planet, ring = _planet(x, y, s)
    alpha = max(planet, ring)
    return bytes((255, 255, 255, int(alpha * 255)))


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    _png(OUT / "color.png", 192, color_pixel)
    _png(OUT / "outline.png", 32, outline_pixel)
    print(f"íconos escritos en {OUT}")
