"""Run one X3 scenario from reset, using a disposable generated public card."""
import argparse
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

from reference import compare, wire

ui = Path(__file__).resolve().parents[1] / "ui_screens"
sys.path.insert(0, str(ui))
from fixtures import prepare, cover_png
from capture import activity_at, records


def check_run(a):
    wire_path = a.out / "wire.txt"
    _, resets, triggers = wire(wire_path)
    steps = records(a.out / "emu" / "run.jsonl")
    console = records(a.out / "emu" / "console.jsonl")
    end = steps[-1]
    expected_activity = {
        "hotspot": "CrossPointWebServer", "image": "EpubReader", "connectivity": "Settings",
        "koreader-settings": "KOReaderSettings", "keyboard-text": "KeyboardEntry", "home": "Home",
        "menu": "EpubReaderMenu", "display-settings": "Settings", "sleep-picker": "Settings",
        "sleep": "Sleep", "wake": "Home", "toolbar": "EpubReader", "first-open": "EpubReader", "reopen": "EpubReader",
    }
    for shot in (s for s in steps if s.get("step") == "shot"):
        activity = activity_at(console, shot["t"])
        expected = "EpubReader" if shot["name"].startswith("turn-") else expected_activity[shot["name"]]
        if activity != expected:
            raise SystemExit(f"{shot['name']}: expected {expected}, saw {activity}")
    logs = "\n".join(row["line"] for row in console)
    markers = {
        "reader": ["Cache not found, building", "Cache found, skipping build"],
        "sleep": ["Entering deep sleep"], "file-transfer": ["Web server started successfully"],
        "image": ["PNG decoding complete"],
    }
    for marker in ["-> UC8253", *markers.get(a.scenario, [])]:
        if marker not in logs:
            raise SystemExit(f"missing scenario evidence: {marker}")
    if a.scenario == "reader":
        pages = [int(n) for n in re.findall(r"Progress saved: spine=0 offset=\d+ page=(\d+)", logs)]
        if pages != [*range(13), 12]:
            raise SystemExit(f"reader turn/reopen mismatch: {pages}")
    if not end["ok"] or triggers != end["metrics"]["panel_refreshes"]:
        raise SystemExit("incomplete run or disagreement with controller refresh count")
    if len(resets) != (2 if a.scenario == "sleep" else 1):
        raise SystemExit("unexpected reset count")
    heap = [sys.executable, Path(__file__).with_name("reference.py"), "heap", "--events", a.out / "heap.bin",
            "--wire", wire_path, "--elf", a.firmware / "firmware.elf", "--addr2line", a.addr2line,
            "--permanent", str(a.permanent)]
    if a.permanent == 1:
        heap.extend(["--baseline-scenario", a.scenario])
    with (a.out / "allocations.json").open("w") as result:
        subprocess.run(heap, check=True, stdout=result)
    compare(Path(__file__).with_name("goldens") / (a.scenario + ".txt.gz"), wire_path)


def capture(a):
    a.out.mkdir(parents=True, exist_ok=False)
    script = Path(__file__).with_name("scenarios") / (a.scenario + ".txt")
    media = []
    settings = json.loads((ui / "screens.json").read_text())["settings"]
    settings.update(orientation=0, screenInverted=0, readerMenuStyle=int(a.scenario == "toolbar"))
    for name, value in [("settings", settings), ("state", {"showBootScreen": True})]:
        path = a.out / (name + ".json")
        path.write_text(json.dumps(value))
        media.extend(["--put", f"{path}=/.crosspoint"])
    kind = {"toolbar": "reader", "image": "reader", "reader": "reader"}.get(a.scenario, "empty")
    assets = prepare(a.out, kind)
    if a.scenario in ("reader", "image"):
        book = assets[0][0]
        image = a.out / "test.png"
        cover_png(image)
        with zipfile.ZipFile(book) as original:
            entries = [(i, original.read(i)) for i in original.infolist()]
        with zipfile.ZipFile(book, "w") as archive:
            for info, data in entries:
                if info.filename == "one.xhtml" and a.scenario == "reader":
                    data = data.replace(b"</body>", b"<p>A public reading fixture with enough text for twelve page turns.</p>" * 240 + b"</body>")
                if info.filename == "one.xhtml" and a.scenario == "image":
                    data = data.split(b"<body>")[0] + b'<body><img src="test.png" alt="pattern"/></body></html>'
                if info.filename == "book.opf":
                    data = data.replace(b"</manifest>", b'<item id="image" href="test.png" media-type="image/png"/></manifest>')
                archive.writestr(info, data)
            archive.writestr(zipfile.ZipInfo("test.png", (2026, 1, 1, 0, 0, 0)), image.read_bytes())
    for path, destination in assets:
        media.extend(["--put", f"{path}={destination}"])
    subprocess.run([a.cli, "run", a.firmware, "--machine", "x3", "--qemu", a.qemu,
                    "--sleep", "off", "--timeout", "900", "--rtc", "2026-01-01T09:00:00",
                    *media, "--script", script, "--out", a.out / "emu",
                    "--qemu-arg=-snapshot", "--qemu-arg=-plugin",
                    f"--qemu-arg={a.wire_plugin},out={a.out}/wire.txt", "--qemu-arg=-plugin",
                    f"--qemu-arg={a.heap_plugin},elf={a.firmware}/firmware.elf,out={a.out}/heap.bin,depth=20"],
                   check=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for option in ("firmware", "out"):
        p.add_argument("--" + option, required=True, type=Path)
    for option in ("cli", "qemu", "wire-plugin", "heap-plugin"):
        p.add_argument("--" + option, type=Path)
    p.add_argument("--check-only", action="store_true", help="validate an existing completed capture")
    p.add_argument("--addr2line", type=Path, default="riscv32-esp-elf-addr2line")
    p.add_argument("--permanent", type=int, choices=(0, 1), default=1)
    p.add_argument("scenario", choices=sorted(s.stem for s in Path(__file__).with_name("scenarios").glob("*.txt")))
    a = p.parse_args()
    a.out = a.out.resolve()
    a.firmware = a.firmware.resolve()
    if not a.check_only:
        if None in (a.cli, a.qemu, a.wire_plugin, a.heap_plugin):
            p.error("capture requires --cli, --qemu, --wire-plugin and --heap-plugin")
        a.wire_plugin = a.wire_plugin.resolve()
        a.heap_plugin = a.heap_plugin.resolve()
        capture(a)
    check_run(a)
