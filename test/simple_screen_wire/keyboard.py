"""Verify the actual parent's X3 keyboard burst and refresh-paced diagnostic route."""
import argparse
from difflib import SequenceMatcher
import json
from pathlib import Path

from verify import (HERE, check_emulator_image, check_identity, composed_sha256, digest,
                    distinct, inventory, panel_reference, read, require, verify_bands)

from wire_receipt import verify_wire
from reference import heap_records


PACED_SCRIPT = "4b077a177b709cf82974f09d731b7aaaa329f2bf683bb88e475d701c818064bb"
INSTRUCTION_PLUGIN = "0abb5873627bdb42b0faa846572fc2d639c1866f995def07b59040775563dedc"


def milestones(ref, folder, events, panel):
    console = ref.records(folder / "emu/console.jsonl")
    shots = [s for s in events if s.get("step") == "shot"]
    expected = read(HERE / "keyboard-shots.json")[panel]
    observed = [[s["name"], s["pixels_sha256"], digest(folder / "emu" / s["file"])] for s in shots]
    require(observed == expected, f"{folder}: changed keyboard milestone")
    require([ref.activity_at(console, s["t"]) for s in shots] == ["Settings", "KOReaderSettings", "KeyboardEntry"],
            f"{folder}: wrong keyboard activity")
    return console


def workload(ref, folder, case, gold, events):
    script = folder / "steps.txt"
    expected = gold["script_sha256"] if case == "burst" else PACED_SCRIPT
    require(digest(script) == digest(folder / "emu/script.txt") == expected, f"{folder}: wrong keyboard workload")
    ref.validate_steps(events, script, folder / "emu")
    start = events[0]
    cmd = start["qemu"]
    machine = "x4" if case == "x4" else "x3"
    require(start["machine"] == machine == cmd[cmd.index("-machine") + 1] and
            ("uc8279.uc8253=off" in cmd) == (case == "uc8279d"), "wrong keyboard panel")
    require(cmd[cmd.index("-rtc") + 1] == f"base={ref.RTC},clock=vm" and
            ref.staged_hashes(folder, start) == gold["media"], "wrong keyboard media or clock")
    tools = dict(gold["tools"])
    board = case in ("x4", "uc8279d")
    if board:
        tools["instruction_plugin"] = INSTRUCTION_PLUGIN
    require(read(folder / "tools.json") == tools, "wrong keyboard capture tools")
    plugin_names = (["instruction_plugin"] if board else []) + ["wire_plugin"]
    if case != "paced":
        plugin_names.append("heap_plugin")
    plugins = [cmd[i + 1] for i, token in enumerate(cmd) if token == "-plugin"]
    require([digest(Path(plugin.split(",")[0])) for plugin in plugins] == [tools[n] for n in plugin_names],
            "wrong launched observers")
    require(digest(Path(cmd[0])) == tools["qemu"], "wrong launched QEMU")
    return milestones(ref, folder, events, case if board else "burst")


def diagnostic_burst(parent, actual, refreshes):
    changes = [op for op in SequenceMatcher(None, parent, actual, autojunk=False).get_opcodes() if op[0] != "equal"]
    require(not changes or (refreshes == 15 and changes == [("delete", 148, 160, 148, 148)]),
            f"unreviewed diagnostic burst difference ({len(actual) - 1} CS / {refreshes} refreshes): {changes}")
    return changes


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("--pins", required=True, type=Path)
    p.add_argument("--integration-pins", required=True, type=Path)
    p.add_argument("--reference-root", type=Path, default=HERE.parent / "panel_reference")
    p.add_argument("--addr2line", required=True)
    p.add_argument("--cli", required=True)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    pins = read(a.pins)
    pins["integration"] = read(a.integration_pins)["release"]
    roles = ("base", "integration", "release", "comparison")
    distinct({k: v["firmware"] for k, v in pins.items()}, roles)
    inventory(a.root, [f"{case}-{role}" for case in ("paced", "burst") for role in roles])
    ref = panel_reference(a.reference_root)
    gold = read(a.reference_root / "goldens/keyboard.json")
    golden = a.reference_root / "goldens/keyboard.txt.gz"
    require(digest(golden) == gold["trace_sha256"], "wrong keyboard reference")
    report = {}
    for case in ("burst", "paced"):
        streams = {}
        for role in roles:
            folder = a.root / f"{case}-{role}"
            image = check_identity(ref, role, pins[role], read(folder / "firmware-id.json"), a.addr2line)
            events = ref.records(folder / "emu/run.jsonl")
            flash_sha = composed_sha256(image, "x3", a.cli)
            check_emulator_image(events[0], image, flash_sha)
            verify_wire(folder, flash_sha)
            console = workload(ref, folder, case, gold, events)
            path = folder / "wire.txt"
            frames, resets, n = ref.wire(path)
            require(len(resets) == 1 and n == events[-1]["metrics"]["panel_refreshes"], "inconsistent refreshes")
            if case == "burst":
                for _ in heap_records(folder / "heap.bin", resets, True):
                    pass
            bands = ([1, 6, 7, 8, 9, 10, 11, 15, 16] if n == 16 else [1, 6, 7, 8, 9, 10, 14, 15])
            verify_bands(console, bands if role == "comparison" else [], n)
            changes = []
            if role == "base":
                ref.compare(golden, path)
            elif role == "integration":
                ref.compare(streams["base"], path)
            elif case == "burst" and role == "comparison":
                parent = ref.wire(streams["integration"])[0]
                changes = diagnostic_burst(parent, frames, n)
                if not changes:
                    ref.compare(streams["integration"], path)
            else:
                ref.compare(streams["integration"], path)
            streams[role] = path
            report[folder.name] = dict(cs=len(frames) - 1, refreshes=n, edits_from_reference=changes,
                                       wire_parity=not changes)
    a.out.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
