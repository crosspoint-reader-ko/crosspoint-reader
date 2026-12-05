"""Synthetic SD card files for the emulator tests: a book of each kind and a sleep image."""

import json
import struct
import zipfile
from pathlib import Path

PARAGRAPH = (
    "새는 알에서 나오려고 투쟁한다. 알은 세계이다. 태어나려는 자는 하나의 세계를 깨뜨려야 한다. "
    "The quick brown fox jumps over the lazy dog. 0123456789. "
)


def epub(path, chapters=3, paragraphs=40):
    files = {
        "META-INF/container.xml": (
            '<?xml version="1.0"?><container version="1.0" '
            'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
            '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
            "</rootfiles></container>"
        ),
    }
    manifest, spine, nav = [], [], []
    for i in range(1, chapters + 1):
        body = "".join(f"<p>{i}-{n}. {PARAGRAPH}</p>" for n in range(paragraphs))
        files[f"OEBPS/c{i}.xhtml"] = (
            '<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml">'
            f"<head><title>{i}장</title></head><body><h1>{i}장</h1>{body}</body></html>"
        )
        manifest.append(f'<item id="c{i}" href="c{i}.xhtml" media-type="application/xhtml+xml"/>')
        spine.append(f'<itemref idref="c{i}"/>')
        nav.append(f'<li><a href="c{i}.xhtml">{i}장</a></li>')
    files["OEBPS/nav.xhtml"] = (
        '<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml" '
        'xmlns:epub="http://www.idpf.org/2007/ops"><head><title>목차</title></head><body>'
        f'<nav epub:type="toc"><ol>{"".join(nav)}</ol></nav></body></html>'
    )
    files["OEBPS/content.opf"] = (
        '<?xml version="1.0" encoding="utf-8"?><package xmlns="http://www.idpf.org/2007/opf" '
        'version="3.0" unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        '<dc:identifier id="id">emu-test-book</dc:identifier><dc:title>시험 책</dc:title>'
        "<dc:language>ko</dc:language><dc:creator>CrossPoint</dc:creator></metadata><manifest>"
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
        f'{"".join(manifest)}</manifest><spine>{"".join(spine)}</spine></package>'
    )
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip")  # first and stored
        for name, text in files.items():
            z.writestr(name, text, compress_type=zipfile.ZIP_DEFLATED)


def txt(path, paragraphs=120):
    Path(path).write_text("\n".join(f"{n}. {PARAGRAPH}" for n in range(paragraphs)), encoding="utf-8")


def bmp(path, width=528, height=792):
    """1-bit BMP: the top half black, the bottom half white."""
    stride = (width + 31) // 32 * 4
    pixels = bytearray()
    for y in range(height):  # bottom-up rows
        pixels += (b"\xff" if y < height // 2 else b"\x00") * stride
    header = struct.pack("<2sIHHI", b"BM", 62 + len(pixels), 0, 0, 62)
    info = struct.pack("<IiiHHIIiiII", 40, width, height, 1, 1, 0, len(pixels), 2835, 2835, 2, 2)
    palette = b"\x00\x00\x00\x00\xff\xff\xff\x00"  # index 0 black, 1 white
    Path(path).write_bytes(header + info + palette + pixels)


def card(root):
    """Write the card's files under root and return it."""
    root = Path(root)
    (root / "books").mkdir(parents=True, exist_ok=True)
    (root / "sleep").mkdir(exist_ok=True)
    epub(root / "books" / "book.epub")
    txt(root / "books" / "note.txt")
    bmp(root / "sleep" / "half.bmp")
    # The emulator's open access point, saved so network mode joins it by itself.
    (root / ".crosspoint").mkdir(exist_ok=True)
    wifi = {"credentials": [{"ssid": "PICSimLabWifi", "password_obf": ""}], "lastConnectedSsid": "PICSimLabWifi"}
    (root / ".crosspoint" / "wifi.json").write_text(json.dumps(wifi))
    return root
