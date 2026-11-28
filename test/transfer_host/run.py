"""Run from a reader checkout. Read source exclusively from the requested Git objects."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import resource
import signal
import subprocess as sp

HERE = Path(__file__).resolve().parent


def git(repo, *args):
    return sp.check_output(["git", "-C", repo, *args])


def materialize(repo, pin, paths, dest):
    manifest = {}
    for line in git(repo, "ls-tree", "-r", pin, "--", *paths).splitlines():
        meta, name = line.decode().split("\t")
        oid = meta.split()[2]
        data = git(repo, "cat-file", "blob", oid)
        path = dest / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        content = path.read_bytes()
        computed = hashlib.sha1(
            b"blob " + str(len(content)).encode() + b"\0" + content
        ).hexdigest()
        if computed != oid:
            raise ValueError(name)
        manifest[name] = oid
    return manifest


def build(repo, pin, root, sdk_pin):
    sdk = repo / "freeink-sdk"
    display = "libs/display/FreeInkDisplay"
    board = "libs/hardware/BoardConfig/include/PanelDrivers.h"
    sdk_files = [
        display + "/src/bus",
        display + "/src/driver",
        display + "/include",
        board,
    ]
    reader_files = [
        "rust/crates/xp-display/src",
        "rust/crates/xp-display/include",
        "test/display_trace/stubs/freertos",
        "test/display_trace/stubs/driver",
    ]
    provenance = {
        "reader": pin,
        "sdk": sdk_pin,
        "sdk_files": materialize(sdk, sdk_pin, sdk_files, root / "sdk"),
        "reader_files": materialize(repo, pin, reader_files, root / "reader"),
    }
    (root / "source-blobs.json").write_text(json.dumps(provenance, indent=2) + "\n")
    r = root / "reader/rust/crates/xp-display"
    s = root / "sdk" / display
    rust = ["rustc", "--edition=2021", "-C", "panic=abort"]
    sp.run(
        [
            *rust,
            "--crate-name=xp_display",
            "--crate-type=rlib",
            "--cfg",
            'feature="uc8253"',
            r / "src/lib.rs",
            "-o",
            root / "libxp_display.rlib",
        ],
        check=True,
    )
    sp.run(
        [
            *rust,
            "--crate-type=staticlib",
            HERE / "panel.rs",
            "--extern",
            "xp_display=" + str(root / "libxp_display.rlib"),
            "-o",
            root / "libpanel.a",
        ],
        check=True,
    )
    exe = root / "peripheral"
    sp.run(
        [
            os.environ.get("CXX", "c++"),
            "-std=c++20",
            "-DFREEINK_DEVICE_X3=1",
            "-DCONFIG_IDF_TARGET_ESP32C3=1",
            "-I" + str(HERE / "stubs"),
            "-I" + str(root / "reader/test/display_trace/stubs"),
            "-I" + str((root / "sdk" / board).parent),
            "-I" + str(r / "include"),
            "-I" + str(s / "src"),
            "-I" + str(s / "include"),
            HERE / "peripheral.cpp",
            HERE / "bridge.cpp",
            s / "src/bus/EpdBus.cpp",
            s / "src/bus/X3BandTransfer.cpp",
            s / "src/driver/RustPanelDriver.cpp",
            root / "libpanel.a",
            "-o",
            exe,
        ],
        check=True,
    )
    return exe


def run(exe, fault, pos, control):
    p = sp.run([exe, fault, pos, control], capture_output=True, text=True, timeout=8)
    events = []
    for line in p.stdout.splitlines():
        name, *fields = line.split()
        events.append((name, {k: int(v) for k, v in (f.split("=") for f in fields)}))
    return p, events


def require(ok, why):
    if not ok:
        raise ValueError(why)


def gate(fault, pos, proc, events):
    names = [n for n, _ in events]
    if fault not in ("source", "update", "usr"):
        consumer = next((m for n, m in events if n == "consumer"), None)
        require(
            consumer
            and consumer["cs"] == 1
            and consumer["bytes"] == 120384
            and consumer["irq"] == 0
            and consumer["cmd"] == 0x92,
            "incomplete bytes, CS, IRQ or trailing command at consumer",
        )
        require(
            proc.returncode == 0 and names[-1:] == ["complete"],
            "incomplete refusal recovery",
        )
        return
    require(
        not proc.stderr and proc.returncode == -signal.SIGABRT, "missing host abort"
    )
    require(
        names.count("boundary") == 1 and "unexpected-return" not in names,
        "wrong active bus",
    )
    start = names.index("boundary")
    initial = events[start][1]
    last = events[-1][1]
    require("lowered" not in names[start:], "panel reselected after boundary")
    if fault == "source":
        require("enabled" not in names[start:], "source interrupt re-enabled after boundary")
    require(
        initial["cs"] == 0 and last["cs"] == 1 and last["edges"] == 1,
        "missing single CS rise",
    )
    for _, m in events[start:]:
        for key in ("commands", "spi", "launches", "bytes", "refresh"):
            require(m[key] == initial[key], "bus advanced after boundary")
    if fault == "source":
        require(
            initial["irq"] == 1
            and initial["paints"] == 2
            and initial["prefix"] == 64
            and names[start:] == ["boundary", "raised", "masked", "isolated"]
            and last["irq"] == 0
            and last["logs"] == 1,
            "missing source isolation before diagnostic",
        )
        return
    require(
        last["cmd"] == (0x13 if pos == "first" else 0x10)
        and last["refresh"] == int(pos != "first"),
        "wrong plane",
    )
    prefix = 64 if pos == "gray" else 4752 + (64 if fault == "usr" else 0)
    require(
        initial["prefix"] == prefix and initial["gray"] == int(pos == "gray"),
        "wrong band offset or phase",
    )
    plane_start = {"first": 0, "later": 52272, "gray": 104544 + 7920}[pos]
    require(initial["bytes"] == plane_start + prefix, "wrong absolute FIFO offset")
    require(
        names.count("poll") == 1
        and names[-1] == "raised"
        and last["polls"] >= 1000
        and 1000000 <= last["elapsed"] <= 1002000
        and last["disables"] > 0,
        "missing bounded task deadline",
    )
    require(
        last["updates"] == (4096 if fault == "update" else 0), "wrong UPDATE handoff"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument(
        "--sdk", help="optional expected SDK revision in addition to reader gitlink"
    )
    parser.add_argument("--reader", default="HEAD")
    parser.add_argument("--build", type=Path, required=True)
    args = parser.parse_args()
    root = args.build.resolve()
    root.mkdir(parents=True, exist_ok=True)
    repo = args.repo.resolve()
    pin = git(repo, "rev-parse", args.reader + "^{commit}").decode().strip()
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    sdk_pin = git(repo, "rev-parse", pin + ":freeink-sdk").decode().strip()
    if (
        args.sdk
        and git(repo / "freeink-sdk", "rev-parse", args.sdk + "^{commit}")
        .decode()
        .strip()
        != sdk_pin
    ):
        raise ValueError("reader gitlink differs from expected SDK")
    exe = build(repo, pin, root, sdk_pin)
    cases = [
        (f, p, "none") for f in ("usr", "update") for p in ("first", "later", "gray")
    ]
    cases.extend(
        (f, "first", "none")
        for f in (
            "source",
            "control",
            "delay",
            "reject",
            "owner",
            "allocation",
            "registration",
            "cancel",
            "brief-update",
            "brief-usr",
        )
    )
    cases.append(("reject", "gray", "none"))
    cases.extend(
        (f, p, "cs") for f in ("usr", "update") for p in ("first", "later", "gray")
    )
    cases.extend(
        [("source", "first", c) for c in ("cs", "irq", "lookup")]
        + [
            ("usr", "first", "reselect"),
            ("source", "first", "reenable-irq"),
            ("delay", "first", "drain"),
        ]
    )
    for fault, pos, control in cases:
        p, events = run(exe, fault, pos, control)
        name = "-".join((fault, pos, control))
        (root / (name + ".log")).write_text(
            p.stdout + p.stderr + "\nexit=" + str(p.returncode) + "\n"
        )
        try:
            gate(fault, pos, p, events)
        except ValueError as err:
            if control == "none":
                raise RuntimeError(name + ": " + str(err)) from err
            reason = {
                "cs": "missing single CS rise",
                "irq": "missing source isolation before diagnostic",
                "lookup": "wrong active bus",
                "reselect": "panel reselected after boundary",
                "reenable-irq": "source interrupt re-enabled after boundary",
                "drain": "incomplete bytes, CS, IRQ or trailing command at consumer",
            }[control]
            require(
                str(err) == reason and not p.stderr,
                "negative control failed for an unrelated reason: " + str(err),
            )
            require(
                p.returncode == (0 if control == "drain" else -signal.SIGABRT),
                "unexpected control termination",
            )
            print("REJECT", name, str(err))
        else:
            require(control == "none", "negative control passed")
            print("PASS", name)
    print("reader", pin, "sdk", sdk_pin)


if __name__ == "__main__":
    main()
