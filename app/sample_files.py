"""Tiny, valid sample files generated in code, used by the demo data (no binary files in git).

Writing them by hand is also a nice look at what's inside these formats:
* A PDF is text objects plus a byte-offset table ("xref") so readers can jump to each object.
* A PNG is a signature plus chunks (IHDR = size, IDAT = zlib-compressed pixel rows, IEND), each with a CRC.
"""

from __future__ import annotations

import struct
import zlib


def sample_pdf(title: str, lines: list[str]) -> bytes:
    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    text = ["BT", "/F1 18 Tf", "72 760 Td", f"({esc(title)}) Tj", "/F1 11 Tf"]
    for line in lines:
        text += ["0 -22 Td", f"({esc(line)}) Tj"]
    text.append("ET")
    stream = "\n".join(text).encode("latin-1", "replace")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 842] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(out)


def sample_png(width: int = 320, height: int = 200) -> bytes:
    """A soft grey-green gradient with a darker patch: stands in for a 'damp wall' photo."""
    rows = bytearray()
    for y in range(height):
        rows.append(0)  # filter type 0 (none) for this row
        for x in range(width):
            shade = 200 - y // 4
            in_patch = (x - 210) ** 2 / 2500 + (y - 70) ** 2 / 1200 < 1
            r, g, b = (shade - 70, shade - 55, shade - 75) if in_patch else (shade, shade + 5, shade - 10)
            rows += bytes((max(r, 0), max(g, 0), max(b, 0)))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)  # 8-bit RGB
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(bytes(rows), 9)) \
        + chunk(b"IEND", b"")
