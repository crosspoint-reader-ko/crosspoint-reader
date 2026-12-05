"""Read eink-qemu screenshots (8-bit grayscale PNG) with the standard library only."""

import struct
import zlib


def load(path):
    """Return (width, height, rows), rows as bytes of 0..255 per pixel."""
    data = open(path, "rb").read()
    width, height, depth, color = struct.unpack(">IIBB", data[16:26])
    if data[:8] != b"\x89PNG\r\n\x1a\n" or depth != 8 or color != 0 or data[28] != 0:
        raise ValueError(f"{path}: expected a non-interlaced 8-bit grayscale PNG")
    packed, i = bytearray(), 8
    while i < len(data):
        size, kind = struct.unpack(">I4s", data[i : i + 8])
        if kind == b"IDAT":
            packed += data[i + 8 : i + 8 + size]
        i += 12 + size
    raw = zlib.decompress(bytes(packed))
    rows, prev = [], bytearray(width)
    for y in range(height):
        start = y * (width + 1)
        kind, line = raw[start], bytearray(raw[start + 1 : start + 1 + width])
        for x in range(width):
            a = line[x - 1] if x else 0
            b = prev[x]
            c = prev[x - 1] if x else 0
            if kind == 1:
                line[x] = (line[x] + a) & 255
            elif kind == 2:
                line[x] = (line[x] + b) & 255
            elif kind == 3:
                line[x] = (line[x] + (a + b) // 2) & 255
            elif kind == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[x] = (line[x] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        rows.append(bytes(line))
        prev = line
    return width, height, rows


def highlight(path):
    """The selected list row: the (top, bottom) of the dithered band, or None.

    Every theme draws the selection as a dither, which flips between black and
    white far more often per line than text does.
    """
    width, _, rows = load(path)
    band = [
        y
        for y, row in enumerate(rows)
        if sum(1 for x in range(1, width) if (row[x] < 128) != (row[x - 1] < 128)) > width // 4
    ]
    if not band:
        return None
    # The first run of dithered lines (allowing the dither's own blank lines).
    top = end = band[0]
    for y in band[1:]:
        if y - end > 3:
            break
        end = y
    return top, end


def darkness(path, box=None):
    """Fraction of dark pixels, in box (x, y, w, h) or the whole screen."""
    width, height, rows = load(path)
    x0, y0, w, h = box or (0, 0, width, height)
    dark = sum(1 for y in range(y0, y0 + h) for x in range(x0, x0 + w) if rows[y][x] < 128)
    return dark / (w * h)


def self_test():
    import os
    import tempfile

    def png(rows):
        raw = b"".join(b"\0" + bytes(r) for r in rows)
        chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
        head = struct.pack(">IIBBBBB", len(rows[0]), len(rows), 8, 0, 0, 0, 0)
        return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")

    white = [255] * 40
    dither = [0, 255] * 20
    rows = [white] * 10 + [dither, white] * 5 + [white] * 10
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
        f.write(png(rows))
    try:
        assert highlight(f.name) == (10, 18), highlight(f.name)
        assert abs(darkness(f.name) - 100 / 1200) < 1e-9
    finally:
        os.unlink(f.name)
