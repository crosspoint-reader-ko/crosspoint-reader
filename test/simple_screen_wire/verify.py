"""Verify all three X3 captures against the frozen workload and external build pins."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "panel_reference"))
from flash_image import check_flash, composed_sha256
from wire_receipt import verify_wire


INTEGRATION_SOURCE = "3c2d128be1bcaa2b24922638e5b8c2b95f50e6df"
ROLES = ("base", "release", "comparison")


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def read(path):
    return json.loads(path.read_text())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def panel_reference(root):
    sys.path.insert(0, str(root))
    loader = importlib.util.spec_from_file_location("panel_reference_runner", root / "run.py")
    runner = importlib.util.module_from_spec(loader)
    loader.loader.exec_module(runner)
    return runner


def inventory(folder, cases):
    found = {p.name for p in folder.iterdir() if p.is_dir()}
    require(found == set(cases), f"{folder}: missing or unexpected cases {found ^ set(cases)}")


def distinct(fingerprints, roles=ROLES):
    require(set(fingerprints) == set(roles), f"expected these roles: {roles}")
    for key in ("firmware.bin", "firmware.elf"):
        values = [fingerprints[role][key] for role in roles]
        require(all(re.fullmatch(r"[0-9a-f]{64}", v) for v in values) and len(set(values)) == len(roles),
                f"{key}: firmware identities must be distinct")


def check_identity(ref, role, pin, manifest, addr2line):
    image = Path(pin["image"]).resolve()
    if role == "integration":
        require(pin["source"] == INTEGRATION_SOURCE, "wrong integration parent revision")
    expected = pin["firmware"]
    require(ref.identity(image, pin["source"], role == "base", addr2line)["firmware"] == expected,
            f"{role}: build disagrees with independent image pins")
    require(all(manifest.get(n) == sha for n, sha in expected.items()),
            f"{role}: capture used a different build")
    return image


def check_emulator_image(start, image, flash_sha=None):
    require(Path(start["flash"]["app"]).resolve() == image / "firmware.bin"
            and Path(start["elf"]).resolve() == image / "firmware.elf", "wrong image in emulator start record")
    if flash_sha is None:
        flash_sha = composed_sha256(image, start["machine"])
    check_flash(start, flash_sha)


def verify_bands(console, expected, refreshes):
    completed = []
    refresh = 1
    for row in console:
        line = row["line"]
        if "[FBF]" in line:
            require(re.fullmatch(r"\[\d+\] \[INF\] \[FBF\] Compared bands=32 rows=528 last=1", line),
                    f"failed or incomplete comparison: {line}")
            completed.append(refresh)
        if "Wait complete:  X3_DRF" in line:
            refresh += 1
    require(refresh == refreshes + 1, "wrong number of completed panel refreshes")
    require(completed == expected, f"expected comparisons at refreshes {expected}, observed {completed}")


def verify_case(ref, folder, spec, image, role, flash_sha):
    require((folder / "result.txt").read_text().strip() == "PASS", f"{folder}: capture failed")
    steps = folder / "steps.txt"
    emu = folder / "emu"
    require(digest(steps) == digest(emu / "script.txt") == spec["script_sha256"], f"{folder}: wrong workload")
    events = ref.records(emu / "run.jsonl")
    ref.validate_steps(events, steps, emu)
    start = events[0]
    require(start["machine"] == "x3" and "uc8279.uc8253=off" not in start["qemu"], "wrong paced panel")
    check_emulator_image(start, image, flash_sha)
    verify_wire(folder, flash_sha)
    console = ref.records(emu / "console.jsonl")
    frames, resets, refreshes = ref.wire(folder / "wire.txt")
    require(len(resets) == 1 and spec["refreshes"] == refreshes == events[-1]["metrics"]["panel_refreshes"],
            f"{folder}: reset or refresh count changed")
    expected_comparisons = spec["converted_refreshes"] if role == "comparison" else []
    verify_bands(console, expected_comparisons, refreshes)
    shots = [e for e in events if e.get("step") == "shot"]
    observed = [[s["name"], ref.activity_at(console, s["t"]), s["pixels_sha256"], digest(emu / s["file"])]
                for s in shots]
    require(observed == spec["shots"], f"{folder}: missing or changed screenshot, order or activity")
    done = [e["t"] for e in console if "Wait complete:  X3_DRF" in e["line"]]
    cs = frames[1:]
    triggers = [i for i, row in enumerate(cs) if row.startswith("12 ")]
    require(len(triggers) == refreshes, f"{folder}: unsupported refresh framing")
    segments = []
    previous = 0
    for shot in shots:
        n = sum(t <= shot["t"] for t in done)
        require(n > 0, f"{folder}: screenshot before first refresh")
        drf = triggers[n - 1]
        end = drf + 4
        require([r.split()[0] for r in cs[drf + 1:end]] == ["10", "-", "11"],
                f"{folder}: incomplete post-refresh upload")
        segment = cs[previous:end]
        segments.append(dict(screen=shot["name"], frames=len(segment), through_refresh=n,
                             wire_sha256=hashlib.sha256(("\n".join(segment) + "\n").encode()).hexdigest()))
        previous = end
    require(previous == len(cs) and n == refreshes, f"{folder}: final shot omitted wire records")
    return dict(cs=len(cs), refreshes=refreshes, shots=segments)


def verify_role(ref, folder, role, pin, cases, addr2line, cli=None):
    inventory(folder, cases)
    image = check_identity(ref, role, pin, read(folder / "firmware-id.json"), addr2line)
    flash_sha = composed_sha256(image, "x3", cli)
    return {name: verify_case(ref, folder / name, spec, image, role, flash_sha) for name, spec in cases.items()}


def verify(root, pins, labels, ref, addr2line, cli=None):
    cases = read(HERE / "cases.json")
    require(len(cases) == 12 and sum(len(c["shots"]) for c in cases.values()) == 38, "wrong frozen inventory")
    roles = ("base", "integration", "release", "comparison") if "integration" in labels else ROLES
    distinct({role: p["firmware"] for role, p in pins.items()}, roles)
    require(len({(root / label).resolve() for label in labels.values()}) == len(roles), "cannot compare a capture with itself")
    result = {}
    for role in roles:
        folder = root / labels[role]
        result[role] = verify_role(ref, folder, role, pins[role], cases, addr2line, cli)
        for name, measurements in result[role].items():
            if role != "base":
                ref.compare(root / labels["base"] / name / "wire.txt", folder / name / "wire.txt")
                if role in ("release", "comparison") and "integration" in labels:
                    ref.compare(root / labels["integration"] / name / "wire.txt", folder / name / "wire.txt")
                require(measurements == result["base"][name], f"{folder / name}: checkpoint differed")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--pins", required=True, type=Path, help="build identities recorded independently of captures")
    parser.add_argument("--reference-root", type=Path, default=HERE.parent / "panel_reference")
    parser.add_argument("--addr2line", default="riscv32-esp-elf-addr2line")
    for role in ROLES:
        parser.add_argument("--" + role, required=True)
    parser.add_argument("--cli", help="offline flash composer (default: EINK_CLI or eink-qemu on PATH)")
    parser.add_argument("--integration", help="directory of actual unit parent captures")
    parser.add_argument("--integration-pins", type=Path, help="independent release pin for that parent")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    pins = read(args.pins)
    labels = {r: getattr(args, r) for r in ROLES}
    if args.integration or args.integration_pins:
        if not (args.integration and args.integration_pins):
            parser.error("integration directory and integration pins must be supplied together")
        pins["integration"] = read(args.integration_pins)["release"]
        labels["integration"] = args.integration
    result = verify(args.root, pins, labels, panel_reference(args.reference_root), args.addr2line, args.cli)
    args.out.write_text(json.dumps(result, indent=2) + "\n")
    for role, cases in result.items():
        print(role, len(cases), "cases,", sum(c["cs"] for c in cases.values()), "CS frames,",
              sum(c["refreshes"] for c in cases.values()), "refreshes")
