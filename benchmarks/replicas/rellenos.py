"""Pone imágenes y sonidos de relleno donde la réplica los pide: el encargo solo puede dar sus nombres.

python rellenos.py REPLICA ENCARGO.md
"""

import re
import struct
import sys
import zlib
from pathlib import Path


def png(w: int, h: int) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    rows = (b"\0" + b"\x60\xa0\xe0\xff" * w) * h
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">2I5B", w, h, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def wav(n: int = 2205) -> bytes:
    return (
        b"RIFF"
        + struct.pack("<I", 36 + n * 2)
        + b"WAVEfmt "
        + struct.pack("<IHHIIHH", 16, 1, 1, 22050, 44100, 2, 16)
        + b"data"
        + struct.pack("<I", n * 2)
        + bytes(n * 2)
    )


def main() -> None:
    root = Path(sys.argv[1]).resolve()
    sizes = {n: (int(w), int(h)) for n, w, h in re.findall(r"([^\s,]+\.png) \((\d+)×(\d+) px\)", Path(sys.argv[2]).read_text("utf-8"))}
    make = {".png": lambda n: png(*sizes.get(n, (64, 64))), ".wav": lambda n: wav(), ".svg": lambda n: b'<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64"><path d="M4 4 60 32 4 60z" fill="#6ae"/></svg>'}  # fmt: skip
    asked = {m for p in root.rglob("*") if p.suffix in {".tscn", ".gd"} for m in re.findall(r'res://([^"\s]+)', p.read_text("utf-8"))}
    for name in sorted(asked):
        path = (root / name).resolve()
        if root in path.parents and not path.exists():
            if path.suffix not in make:
                print("sin relleno:", name)
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(make[path.suffix](path.name))
            print("relleno:", name)


if __name__ == "__main__":
    main()
