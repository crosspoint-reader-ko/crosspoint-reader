"""Run one X3 scenario from reset, using a disposable generated public card."""
import argparse
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

from flash_image import check_flash, composed_sha256
from reference import compare, pack, wire
from wire_receipt import record_wire, verify_wire

ui = Path(__file__).resolve().parents[1] / "ui_screens"
sys.path.insert(0, str(ui))
from fixtures import prepare, cover_png
from capture import activity_at, records, save, sha


HERE = Path(__file__).resolve().parent
BASE_SOURCE = "5caf54ee92866801067edfd8a271b0aee8bb0319"
BASE_FIRMWARE = {
    "firmware.bin": "c86a12167e8bfd4637d311986a5f7efd772ce1ee465b0f7e26c91164604c1f2a",
    "firmware.elf": "f1399823a2c1ed7acb8bc4f3eb9cbba09035b185636ea64bb8d553e2f062939a",
}
RTC = "2026-01-01T09:00:00"
BANNER = "2.0.0-dev-serialx/fbf-1-reference-5caf54ee9"
# Frozen CLI PNG of the open Sleep Screen picker, with Dark highlighted.
PICKER_PNG = "c90d5190ac5d356f8c68ba9200d12f6d9d15a2abc37448220de28e7593ed5f5f"


def image_hashes(firmware):
    hashes = {name: sha(firmware / name) for name in BASE_FIRMWARE}
    # ESP-IDF stores the matching ELF SHA-256 in esp_app_desc_t of an X3 app image.
    with (firmware / "firmware.bin").open("rb") as app:
        app.seek(0xb0)
        if app.read(32).hex() != hashes["firmware.elf"]:
            raise ValueError("application descriptor does not match firmware.elf")
    return hashes


def verify_linked_source(firmware, source, addr2line):
    prefix = "__fbf_source_"
    tool = Path(addr2line)
    nm = tool.with_name(tool.name.removesuffix("addr2line") + "nm")
    symbols = subprocess.check_output([nm, "-P", "--extern-only", "--defined-only",
                                       firmware / "firmware.elf"], text=True)
    tags = [line.split() for line in symbols.splitlines() if line.startswith(prefix)]
    if len(tags) != 1 or tags[0][:2] != [prefix + source, "A"] or int(tags[0][2], 16) != 0:
        raise ValueError("capture identity: ELF source symbol disagrees with expected commit")


def identity(firmware, source, base, addr2line):
    if not re.fullmatch(r"[0-9a-f]{40}", source):
        raise ValueError("expected the full firmware source commit")
    hashes = image_hashes(firmware)
    if base and (source != BASE_SOURCE or hashes != BASE_FIRMWARE):
        raise ValueError("expected frozen base firmware and source")
    if not base and (hashes == BASE_FIRMWARE or source == BASE_SOURCE):
        raise ValueError("candidate must be independent of the frozen base")
    observed = {"source": source, "firmware": hashes}
    if not base:
        record = firmware / "panel-build.json"
        if not record.is_file() or json.loads(record.read_text()) != observed:
            raise ValueError("capture identity: build record missing or disagrees with source and artifact hashes")
        verify_linked_source(firmware, source, addr2line)
    return observed


def workload(scenario):
    script = HERE / "scenarios" / (scenario + ".txt")
    return {"scenario": scenario, "script": script.name, "script_sha256": sha(script)}


def validate_steps(rows, script, emu):
    actions = script.read_text().splitlines()
    if len(rows) != len(actions) + 2 or rows[0].get("type") != "start":
        raise ValueError("missing or unexpected workload records")
    end = rows[-1]
    if (end.get("type") != "end" or end.get("ok") is not True or end.get("interrupted") is not False
            or end["error"] is not None or end["failed_step"] is not None or end.get("steps") != len(actions)):
        raise ValueError("missing successful final workload record")
    previous_time = 0
    for index, (row, action) in enumerate(zip(rows[1:-1], actions)):
        kind, _, arg = action.partition(":")
        if (row.get("type") != "step" or row.get("i") != index or row.get("ok") is not True
                or row.get("text") != action or row.get("step") != kind or row["t"] < previous_time):
            raise ValueError(f"expected successful step {index}: {action}")
        previous_time = row["t"]
        if kind == "press":
            key, _, hold = arg.partition(":")
            if row.get("key") != key or (hold and row.get("hold_ms") != int(hold)):
                raise ValueError(f"wrong key or hold duration at step {index}")
        if kind == "wait-log" and arg not in row["line"]:
            raise ValueError(f"wrong log milestone at step {index}")
        if kind == "shot":
            if row.get("name") != arg or row.get("file") != f"shots/{arg}.png":
                raise ValueError(f"wrong shot at step {index}")
            shot = emu / row["file"]
            if not shot.is_file():
                raise ValueError(f"missing screenshot {arg}")
            if arg == "sleep-picker" and sha(shot) != PICKER_PNG:
                raise ValueError("Sleep Screen picker screenshot differs from the frozen open picker")


def capture_files(out, scenario):
    actions = (HERE / "scenarios" / (scenario + ".txt")).read_text().splitlines()
    files = ["wire.txt", "heap.bin", "heap.bin.done", "emu/script.txt", "emu/run.jsonl", "emu/console.jsonl"]
    files.extend(f"emu/shots/{a[5:]}.png" for a in actions if a.startswith("shot:"))
    return {name: sha(out / name) for name in files}


def media_hashes(staged):
    media = {}
    for host, directory in staged:
        files = sorted(host.rglob("*")) if host.is_dir() else [host]
        for file in files:
            if not file.is_dir():
                destination = str(Path(directory) / file.relative_to(host.parent))
                if destination in media:
                    raise ValueError(f"duplicate staged path {destination}")
                media[destination] = sha(file)
    return media


def staged_hashes(out, start):
    # Paths in the CLI start record belong to the original capture, even after archival.
    root = Path(start["run_dir"]).parent
    return media_hashes((out / Path(item["host"]).relative_to(root), item["card_dir"])
                        for item in start["card"]["staged"])


def protocol():
    return {"machine": "x3", "rtc": RTC,
            "sources": {name: sha(HERE / name) for name in ("wire.c", "heaptrace.patch")}}


def tool_hashes(a):
    qemu = a.qemu / "qemu-system-riscv32" if a.qemu.is_dir() else a.qemu
    return {name: sha(path) for name, path in
            (("cli", a.cli), ("qemu", qemu), ("wire_plugin", a.wire_plugin), ("heap_plugin", a.heap_plugin))}


def validate_launch(start, a):
    cmd = start["qemu"]
    qemu = a.qemu / "qemu-system-riscv32" if a.qemu.is_dir() else a.qemu
    plugins = [cmd[i + 1] for i, value in enumerate(cmd) if value == "-plugin"]
    if (start["type"] != "start" or start["machine"] != "x3"
            or cmd[cmd.index("-machine") + 1] != "x3"
            or cmd[cmd.index("-rtc") + 1] != f"base={RTC},clock=vm"
            or not Path(cmd[0]).samefile(qemu)
            or plugins != [f"{a.wire_plugin},out={a.out}/wire.txt",
                           f"{a.heap_plugin},elf={a.firmware}/firmware.elf,out={a.out}/heap.bin,depth=20"]
            or Path(start["flash"]["app"]) != a.firmware / "firmware.bin"
            or Path(start["elf"]) != a.firmware / "firmware.elf"
            or Path(start["run_dir"]) != a.out / "emu"):
        raise ValueError("CLI ran with unexpected inputs or output directory")


def validate_run(out, scenario, expected, addr2line, firmware, permanent, flash_sha):
    wire_path = out / "wire.txt"
    manifest = json.loads((out / "capture.json").read_text())
    steps = records(out / "emu" / "run.jsonl")
    spec = workload(scenario)
    script = HERE / "scenarios" / spec["script"]
    observed = {**expected, **spec, "files": capture_files(out, scenario), "media": staged_hashes(out, steps[0])}
    tools = manifest["tools"]
    if set(tools) != {"cli", "qemu", "wire_plugin", "heap_plugin"} or not all(
            re.fullmatch(r"[0-9a-f]{64}", h) for h in tools.values()):
        raise ValueError("missing capture tool identities")
    observed.update(tools=tools, protocol=protocol())
    # Earlier shared captures already pin both raw files in "files". New
    # captures also pin the receipt that records the observed flash beside them.
    if "wire_receipt_sha256" in manifest:
        observed["wire_receipt_sha256"] = sha(out / "wire-receipt.json")
    if manifest != observed or sha(out / "emu/script.txt") != spec["script_sha256"]:
        raise ValueError("capture identity, workload or recorded content mismatch")
    check_flash(steps[0], flash_sha)
    if "wire_receipt_sha256" in manifest:
        verify_wire(out, flash_sha)
    validate_steps(steps, script, out / "emu")
    _, resets, triggers = wire(wire_path)
    console = records(out / "emu" / "console.jsonl")
    end = steps[-1]
    expected_activity = {
        "hotspot": "CrossPointWebServer", "image": "EpubReader", "connectivity": "Settings",
        "koreader-settings": "KOReaderSettings", "keyboard-text": "KeyboardEntry", "home": "Home",
        "menu": "EpubReaderMenu", "display-settings": "Settings", "sleep-picker": "Settings",
        "sleep": "Sleep", "wake": "Home", "toolbar": "EpubReader", "first-open": "EpubReader", "reopen": "EpubReader",
    }
    for shot in (s for s in steps if s.get("step") == "shot"):
        activity = activity_at(console, shot["t"])
        activity_name = "EpubReader" if shot["name"].startswith("turn-") else expected_activity[shot["name"]]
        if activity != activity_name:
            raise SystemExit(f"{shot['name']}: expected {activity_name}, saw {activity}")
    logs = "\n".join(row["line"] for row in console)
    banners = [row["line"].partition("Starting CrossPoint version ")[2] for row in console
               if "Starting CrossPoint version " in row["line"]]
    if banners != [BANNER] * len(resets):
        raise ValueError("wrong boot banner or missing boot log")
    markers = {
        "reader": ["Cache not found, building", "Cache found, skipping build"],
        "sleep": ["Entering deep sleep"], "file-transfer": ["Web server started successfully"],
        "image": ["PNG decoding complete"],
    }
    for marker in ["-> UC8253", *markers.get(scenario, [])]:
        if marker not in logs:
            raise SystemExit(f"missing scenario evidence: {marker}")
    if scenario == "reader":
        pages = [int(n) for n in re.findall(r"Progress saved: spine=0 offset=\d+ page=(\d+)", logs)]
        if pages != [*range(13), 12]:
            raise SystemExit(f"reader turn/reopen mismatch: {pages}")
    if triggers != end["metrics"]["panel_refreshes"]:
        raise SystemExit("incomplete run or disagreement with controller refresh count")
    if len(resets) != (2 if scenario == "sleep" else 1):
        raise SystemExit("unexpected reset count")
    heap = [sys.executable, Path(__file__).with_name("reference.py"), "heap", "--events", out / "heap.bin",
            "--wire", wire_path, "--elf", firmware / "firmware.elf", "--addr2line", addr2line,
            "--permanent", str(permanent)]
    if permanent == 1:
        heap.extend(["--baseline-scenario", scenario])
    result = subprocess.run(heap, check=True, stdout=subprocess.PIPE)
    (out / "allocations.json").write_bytes(result.stdout)
    return manifest


def capture(a, expected):
    a.out.mkdir(parents=True, exist_ok=False)
    script = HERE / "scenarios" / (a.scenario + ".txt")
    spec = workload(a.scenario)
    staged = []
    settings = json.loads((ui / "screens.json").read_text())["settings"]
    settings.update(orientation=0, screenInverted=0, readerMenuStyle=int(a.scenario == "toolbar"))
    for name, value in [("settings", settings), ("state", {"showBootScreen": True})]:
        path = a.out / (name + ".json")
        path.write_text(json.dumps(value))
        staged.append((path, "/.crosspoint"))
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
    staged.extend(assets)
    media = [arg for path, dest in staged for arg in ("--put", f"{path}={dest}")]
    inputs = {"tools": tool_hashes(a), "protocol": protocol(), "media": media_hashes(staged)}
    subprocess.run([a.cli, "run", a.firmware, "--machine", "x3", "--qemu", a.qemu,
                    "--sleep", "off", "--timeout", "900", "--rtc", RTC,
                    *media, "--script", script, "--out", a.out / "emu",
                    "--qemu-arg=-snapshot", "--qemu-arg=-plugin",
                    f"--qemu-arg={a.wire_plugin},out={a.out}/wire.txt", "--qemu-arg=-plugin",
                    f"--qemu-arg={a.heap_plugin},elf={a.firmware}/firmware.elf,out={a.out}/heap.bin,depth=20"],
                   check=True)

    start = records(a.out / "emu/run.jsonl")[0]
    validate_launch(start, a)
    if (identity(a.firmware, a.source, a.base, a.addr2line) != expected or sha(a.out / "emu/script.txt") != spec["script_sha256"]
            or inputs != {"tools": tool_hashes(a), "protocol": protocol(), "media": staged_hashes(a.out, start)}):
        raise ValueError("capture inputs changed during execution")
    record_wire(a.out, composed_sha256(a.firmware, "x3", a.cli))
    save(a.out / "capture.json", {**expected, **spec, **inputs, "files": capture_files(a.out, a.scenario),
                                  "wire_receipt_sha256": sha(a.out / "wire-receipt.json")})


def comparison_inputs(manifest):
    return {key: manifest[key] for key in ("media", "protocol", "tools")}


def golden_metadata(scenario, manifest, trace):
    return {**workload(scenario), "source": BASE_SOURCE, "firmware": BASE_FIRMWARE,
            **comparison_inputs(manifest), "trace": scenario + ".txt.gz", "trace_sha256": sha(trace)}


def finish(a, expected):
    flash_sha = composed_sha256(a.firmware, "x3", a.cli)

    def validate(out):
        return validate_run(out, a.scenario, expected, a.addr2line, a.firmware, a.permanent, flash_sha)

    manifest = validate(a.out)
    trace = a.goldens / (a.scenario + ".txt.gz")
    metadata = a.goldens / (a.scenario + ".json")
    if a.pack_with:
        repeat = validate(a.pack_with)
        if manifest["files"]["emu/run.jsonl"] == repeat["files"]["emu/run.jsonl"]:
            raise ValueError("reference requires two independent emulator runs")
        if comparison_inputs(manifest) != comparison_inputs(repeat):
            raise ValueError("reference runs used different media, protocol or tools")
        a.goldens.mkdir(parents=True, exist_ok=True)
        if metadata.exists():
            raise ValueError(f"reference metadata already exists: {metadata}")
        pack(a.out / "wire.txt", a.pack_with / "wire.txt", trace)
        save(metadata, golden_metadata(a.scenario, manifest, trace))
    elif not a.base:
        if json.loads(metadata.read_text()) != golden_metadata(a.scenario, manifest, trace):
            raise ValueError("reference provenance or trace digest mismatch")
        compare(trace, a.out / "wire.txt")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for option in ("firmware", "out"):
        p.add_argument("--" + option, required=True, type=Path)
    for option in ("cli", "qemu", "wire-plugin", "heap-plugin"):
        p.add_argument("--" + option, type=Path)
    p.add_argument("--source", required=True, help="expected firmware source commit (40 hex digits)")
    p.add_argument("--base", action="store_true", help="validate the frozen reference build")
    p.add_argument("--pack-with", type=Path, metavar="BASE_RUN", help="pack after validating an independent base run")
    p.add_argument("--goldens", type=Path, default=HERE / "goldens", help="reference traces and trusted provenance")
    p.add_argument("--check-only", action="store_true", help="validate an existing completed capture")
    p.add_argument("--addr2line", type=Path, default="riscv32-esp-elf-addr2line")
    p.add_argument("--permanent", type=int, choices=(0, 1), default=1)
    p.add_argument("scenario", choices=sorted(s.stem for s in Path(__file__).with_name("scenarios").glob("*.txt")))
    a = p.parse_args()
    a.out = a.out.resolve()
    a.firmware = a.firmware.resolve()
    if a.pack_with and not a.base:
        p.error("--pack-with requires --base")
    if a.base and a.permanent != 1:
        p.error("--base requires the baseline allocation inventory")
    expected = identity(a.firmware, a.source, a.base, a.addr2line)
    if not a.check_only:
        if None in (a.cli, a.qemu, a.wire_plugin, a.heap_plugin):
            p.error("capture requires --cli, --qemu, --wire-plugin and --heap-plugin")
        a.wire_plugin = a.wire_plugin.resolve()
        a.heap_plugin = a.heap_plugin.resolve()
        capture(a, expected)
    finish(a, expected)
