#!/usr/bin/env python3
"""Measure two CrossPoint firmware builds in the eink-qemu emulator and compare them.

usage: firmware_bench.py BASE=BUILD_DIR CANDIDATE=BUILD_DIR --epub BOOK --out DIR
Both builds need debug logs (env:default). Times are guest (device) milliseconds.
The book is read three ways: EPUB image page, EPUB text pages, and a TXT of the same text.
"""

import argparse
import html
import json
import os
import posixpath
import re
import statistics
import subprocess
import sys
import urllib.parse
import zipfile
from pathlib import Path
from xml.etree import ElementTree

# Same layout rules on both sides: the C++ Korean fork defaults to character wrap and looser lines.
SETTINGS = {"language": "KOREAN", "characterWrap": 0, "lineHeight": 0}
TURNS = 12
HOLD_MS = 150  # the CLI's default key hold
PAGE = "Page render|Render complete"

EPUB_STEPS = """timeout:600
ready
press:confirm
wait-screen
mark:open
press:confirm
wait-log:{page}
shot:image
mark:leave-image
press:right
wait-log:{page}
mark:image-cached
press:left
wait-log:{page}
mark:walk
repeat:until-log:Loading file: .*{chapter}
press:right
wait-log:{page}
end
wait-log:{page}
wait-log:Time to parse and build pages
mark:turns
repeat:{turns}
press:right
wait-log:{page}
shot:page{{i}}
end
mark:after
heap:reading
"""

TXT_STEPS = """timeout:600
ready
press:confirm
wait-screen
mark:open
press:confirm
wait-log:{page}
wait-quiet:8
mark:turns
repeat:{turns}
press:right
wait-log:{page}
shot:page{{i}}
end
mark:after
heap:reading
"""


def spine(book):
    """Return [(path, markup)] of an EPUB in reading order."""
    container = ElementTree.fromstring(book.read("META-INF/container.xml"))
    opf = container.find(".//{*}rootfile").get("full-path")
    package = ElementTree.fromstring(book.read(opf))
    href = {i.get("id"): i.get("href") for i in package.iterfind(".//{*}item")}
    paths = []
    for ref in package.iterfind(".//{*}itemref"):
        paths.append(posixpath.join(posixpath.dirname(opf), urllib.parse.unquote(href[ref.get("idref")])))
    return [(p, book.read(p).decode("utf-8")) for p in paths]


def paragraphs(markup):
    body = re.search(r"(?s)<body[^>]*>(.*)</body>", markup)
    found = re.findall(r"(?s)<(?:p|h\d)\b[^>]*>(.*?)</(?:p|h\d)>", body.group(1) if body else "")
    text = (" ".join(html.unescape(re.sub(r"<[^>]+>", "", p)).split()) for p in found)
    return [p for p in text if p]


def prepare(epub, work):
    """Write the card contents; return the file name of the first long chapter."""
    with zipfile.ZipFile(epub) as book:
        chapters = [(path, paragraphs(markup)) for path, markup in spine(book)]
    (work / "cfg/.crosspoint").mkdir(parents=True, exist_ok=True)
    (work / "cfg/.crosspoint/settings.json").write_text(json.dumps(SETTINGS))
    (work / "book.epub").write_bytes(Path(epub).read_bytes())
    (work / "book.txt").write_text("\n".join(p for _, ps in chapters for p in ps) + "\n", encoding="utf-8")
    for path, ps in chapters:
        if sum(map(len, ps)) > 10000:
            return posixpath.basename(path)
    sys.exit("no chapter longer than 10000 characters in the book")


def run(cli, firmware, work, book, steps, out):
    script = out.parent / f"{out.name}.steps"
    script.write_text(steps)
    command = [cli, "run", str(firmware), "--machine", "x3", "--elf", "none", "--script", str(script)]
    command += ["--put", str(work / book), "--put", str(work / "cfg/.crosspoint"), "--out", str(out)]
    with open(out.parent / f"{out.name}.stdout", "wb") as log:
        code = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT).returncode
    if code:
        sys.exit(f"{out}: eink-qemu exited with {code}, see {log.name}")
    records = [json.loads(line) for line in (out / "run.jsonl").read_text().splitlines()]
    return records, (out / "log.txt").read_text(errors="replace")


def windows(records):
    """Map mark name -> [(press-to-page ms, wait-log values)] of the page waits in that window."""
    name, press, result = "", None, {}
    for r in records:
        if r.get("step") == "mark":
            name = r["name"]
        elif r.get("step") == "press":
            press = r["guest_ms"] - HOLD_MS  # guest_ms is the end of the hold
        elif r.get("step") == "wait-log" and r.get("fw_ms") and re.search(PAGE, r.get("line", "")) and press:
            result.setdefault(name, []).append((r["fw_ms"] - press, r.get("values", {})))
            press = None
    return result


def log_span(log, first, last):
    """Milliseconds from the first line matching `first` to the next line matching `last`."""
    start = re.search(rf"(?m)^\[(\d+)\].*(?:{first})", log)
    end = start and re.compile(rf"(?m)^\[(\d+)\].*(?:{last})").search(log, start.end())
    return int(end.group(1)) - int(start.group(1)) if end else None


def median(values):
    values = [v for v in values if v is not None]
    return round(statistics.median(values)) if values else None


def measure(cli, firmware, work, chapter, out):
    out.mkdir(parents=True, exist_ok=True)
    fields = {"page": PAGE, "turns": TURNS, "chapter": re.escape(chapter)}
    records, log = run(cli, firmware, work, "book.epub", EPUB_STEPS.format(**fields), out / "epub")
    w = windows(records)
    turns = w["turns"]

    def value(key):
        return median([v.get(key) for _, v in turns])

    heap = [r for r in records if r.get("step") == "heap"][-1]
    after = log[re.search(rf"Loading file: .*{re.escape(chapter)}", log).start():]
    m = {
        "boot_home": next(r["home_fw_ms"] for r in records if r.get("step") == "ready"),
        "image_open": w["open"][0][0],
        "image_decode": log_span(log, "Decoding and caching", "Decode successful"),
        "image_cached": w["image-cached"][0][0],
        "chapter_layout": int(re.search(r"Time to parse and build pages: (\d+) ms", after).group(1)),
        "epub_turn": median([ms for ms, _ in turns]),
        "epub_bw": value("bw_render_ms"),
        "epub_gray": median([v.get("gray_lsb_ms", 0) + v.get("gray_msb_ms", 0) for _, v in turns]),
        "epub_display": median([v.get("display_ms", 0) + v.get("gray_display_ms", 0) for _, v in turns]),
        "epub_total": value("total_ms"),
        "epub_free": heap["free"],
        "epub_min": heap["min_free"],
    }
    records, log = run(cli, firmware, work, "book.txt", TXT_STEPS.format(**fields), out / "txt")
    w = windows(records)
    heap = [r for r in records if r.get("step") == "heap"][-1]
    m |= {
        "txt_open": w["open"][0][0],
        "txt_turn": median([ms for ms, _ in w["turns"]]),
        "txt_free": heap["free"],
        "txt_min": heap["min_free"],
        "size": os.path.getsize(Path(firmware) / "firmware.bin"),
    }
    return m


ROWS = [
    ("**EPUB image page** (cover JPEG)", None, None),
    ("First open: key press to finished page", "image_open", "ms"),
    ("JPEG decode and cache write", "image_decode", "ms"),
    ("Return to the page (image cached)", "image_cached", "ms"),
    ("**EPUB text pages**", None, None),
    ("Page turn: key press to finished page, median", "epub_turn", "ms"),
    ("Page render total, median", "epub_total", "ms"),
    ("- black/white glyph drawing", "epub_bw", "ms"),
    ("- gray planes drawing (2)", "epub_gray", "ms"),
    ("- panel refresh", "epub_display", "ms"),
    ("Layout of the first long chapter", "chapter_layout", "ms"),
    ("**TXT pages** (same text)", None, None),
    ("First open: key press to finished page", "txt_open", "ms"),
    ("Page turn: key press to finished page, median", "txt_turn", "ms"),
    ("**Memory and size**", None, None),
    ("Boot to Home", "boot_home", "ms"),
    ("Free heap while reading EPUB", "epub_free", "B"),
    ("Lowest free heap, EPUB run (image decode included)", "epub_min", "B"),
    ("Free heap while reading TXT", "txt_free", "B"),
    ("Lowest free heap, TXT run", "txt_min", "B"),
    ("Firmware image (debug build)", "size", "B"),
]


def table(names, base, cand, book):
    lines = [f"| | {names[0]} | {names[1]} | change |", "|---|---:|---:|---:|"]
    for label, key, unit in ROWS:
        if key is None:
            lines.append(f"| {label} | | | |")
            continue
        a, b = base[key], cand[key]
        change = f"{(b - a) / a * 100:+.1f}%" if a and b is not None else ""
        cell = [("-" if v is None else f"{v:,} {unit}") for v in (a, b)]
        lines.append(f"| {label} | {cell[0]} | {cell[1]} | {change} |")
    lines += [
        "",
        f"Book: {book}, {TURNS} page turns per reader. Emulated X3 (eink-qemu, device timing model), "
        f"settings `{json.dumps(SETTINGS)}`, built-in font. Emulator figures, not a device measurement.",
    ]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("base", help="NAME=BUILD_DIR")
    parser.add_argument("candidate", help="NAME=BUILD_DIR")
    parser.add_argument("--epub", required=True)
    parser.add_argument("--book-title", default="")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--cli", default="eink-qemu")
    args = parser.parse_args()
    out = args.out.resolve()
    work = out / "card"
    work.mkdir(parents=True)
    chapter = prepare(args.epub, work)
    sides = [s.split("=", 1) for s in (args.base, args.candidate)]
    results = [measure(args.cli, Path(path).resolve(), work, chapter, out / name) for name, path in sides]
    names = [name for name, _ in sides]
    (out / "bench.json").write_text(json.dumps(dict(zip(names, results)), indent=2) + "\n")
    text = table(names, *results, args.book_title or Path(args.epub).name)
    (out / "bench.md").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
