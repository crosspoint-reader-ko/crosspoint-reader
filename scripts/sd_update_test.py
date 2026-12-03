#!/usr/bin/env python3
"""SD card firmware update test in the eink-qemu emulator (X3 machine).

Boots OLD, installs NEW from the SD card, then installs OLD again from NEW.
The SD update is the recovery path when OTA is broken, so both directions
must work: a release that cannot install itself, or cannot go back, is not
shipped.

Pass means, from the firmware log:
  - both updates ran (SD update: /1-new.bin, then /2-old.bin),
  - they wrote app1 then app0 and each finished and restarted,
  - the update screen was opened three times, by OLD, NEW and OLD again
    (its build time changes after the first update and comes back after
    the second), so each reboot ran the image just written.

Usage: sd_update_test.py --old old.bin --new new.bin --partitions partitions.csv
"""

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

NEW_NAME = "1-new.bin"  # first in the file picker
OLD_NAME = "2-old.bin"  # second

# Home -> Settings -> System -> "Firmware update from SD card". The test fails
# at the wait-log below if the menu moves; update these presses then.
OPEN_MENU = ["press:up:250", "wait:2", "press:confirm:250", "wait:2", "press:confirm:250", "wait:2"]
OPEN_MENU += ["press:down:250", "wait:2"] * 5
OPEN_MENU += ["press:confirm:250", "wait-log:SdFirmwareUpdateActivity build="]


def update(name, downs):
    steps = OPEN_MENU + ["wait:3"]
    steps += ["press:down:250", "wait:2"] * downs
    # Pick the file, wait out the image check (about 5 s; 12 s for margin), then move from Cancel to OK.
    steps += ["press:confirm:250", "wait:12", "press:down:250", "wait:1", "press:confirm:250"]
    steps += ["timeout:120", f"wait-log:SD update: /{re.escape(name)}"]
    steps += ["timeout:900", "wait-log:SD firmware update complete"]
    steps += ["wait-log:rst:0xc", "wait:15", "timeout:60", f"shot:after-{name[:-4]}"]
    return steps


STEPS = ["ready"] + update(NEW_NAME, 0) + update(OLD_NAME, 1) + OPEN_MENU + ["wait:3", "shot:menu-after"]


def app_version(path):
    """Version string from esp_app_desc_t, right after the first segment header."""
    data = path.read_bytes()[:256]
    if len(data) < 80 or data[0] != 0xE9 or data[32:36] != bytes.fromhex("3254cdab"):
        return "?"
    return data[48:80].split(b"\0")[0].decode(errors="replace")


def run_once(cli, old, card, partitions, script, out):
    if out.exists():
        shutil.rmtree(out)
    command = [cli, "run", str(old), "--machine", "x3", "--partitions", str(partitions), "--elf", "none"]
    command += ["--script", str(script), "--out", str(out), "-q"]
    command += [arg for f in sorted(card.iterdir()) for arg in ("--put", str(f))]
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(f"{out}.stdout", "w") as stdout:
        subprocess.run(command, stdout=stdout, stderr=subprocess.STDOUT, check=False)
    records = (out / "run.jsonl").read_text().splitlines() if (out / "run.jsonl").exists() else []
    return json.loads(records[-1]) if records else {"ok": False, "error": "no run record"}


def check(log):
    """Return a list of failures; empty means pass."""
    failures = []
    builds = re.findall(r"SdFirmwareUpdateActivity build=(.+?) recovery=", log)
    updates = re.findall(r"\[FW\] SD update: (\S+)", log)
    slots = re.findall(r"\[FLASH\] .*dest=(app\d)", log)
    if updates != [f"/{NEW_NAME}", f"/{OLD_NAME}"]:
        failures.append(f"updates {updates}, expected /{NEW_NAME} then /{OLD_NAME}")
    if slots != ["app1", "app0"]:
        failures.append(f"written slots {slots}, expected app1 then app0")
    if log.count("SD firmware update complete, restarting") != 2:
        failures.append("update did not complete twice")
    if log.count("rst:0xc") != 2:
        failures.append(f"{log.count('rst:0xc')} software restarts, expected 2")
    if len(builds) != 3:
        failures.append(f"update screen opened {len(builds)} times, expected 3")
    elif builds[1] == builds[0] or builds[2] != builds[0]:
        failures.append(f"build times {builds}: expected OLD, NEW, OLD")
    return failures


def self_test():
    good = (
        "[FW] SdFirmwareUpdateActivity build=A recovery=0\n[FW] SD update: /1-new.bin (1 bytes)\n"
        "[FLASH] src=x dest=app1 @0\n[FW] SD firmware update complete, restarting\nrst:0xc (RTC)\n"
        "[FW] SdFirmwareUpdateActivity build=B recovery=0\n[FW] SD update: /2-old.bin (1 bytes)\n"
        "[FLASH] src=x dest=app0 @0\n[FW] SD firmware update complete, restarting\nrst:0xc (RTC)\n"
        "[FW] SdFirmwareUpdateActivity build=A recovery=0\n"
    )
    assert check(good) == []
    assert check(good.replace("build=B", "build=A"))  # reboot ran the old image
    assert check(good.rsplit("[FW] Sd", 1)[0])  # never got back to the menu


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--old", type=Path, required=True, help="previous release app image (x3-x4)")
    parser.add_argument("--new", type=Path, required=True, help="app image under test (x3-x4)")
    parser.add_argument("--partitions", type=Path, default=Path("partitions.csv"))
    parser.add_argument("--cli", default="eink-qemu")
    parser.add_argument("--out", type=Path, default=Path("sd-update-out"))
    parser.add_argument("--attempts", type=int, default=3, help="reruns after an emulator clock stall")
    args = parser.parse_args()
    self_test()
    if args.attempts < 1:
        parser.error("--attempts must be at least 1")

    old, new = args.old.resolve(), args.new.resolve()
    if hashlib.sha256(old.read_bytes()).digest() == hashlib.sha256(new.read_bytes()).digest():
        sys.exit("OLD and NEW are the same image; the test would prove nothing")
    print(f"OLD {app_version(old)}  NEW {app_version(new)}")

    work = args.out.resolve()
    card = work / "card"
    shutil.rmtree(card, ignore_errors=True)
    card.mkdir(parents=True)
    shutil.copy(new, card / NEW_NAME)
    shutil.copy(old, card / OLD_NAME)
    script = work / "steps.txt"
    script.write_text("\n".join(STEPS) + "\n")

    for attempt in range(1, args.attempts + 1):
        out = work / f"run-{attempt}"
        result = run_once(args.cli, old, card, args.partitions.resolve(), script, out)
        # The emulator's guest clock sometimes stalls on a busy runner; that is not a firmware failure.
        if "guest clock did not advance" not in str(result.get("error")):
            break
        print(f"attempt {attempt}: {result['error']}; retrying")

    log = (out / "log.txt").read_text(errors="replace") if (out / "log.txt").exists() else ""
    failures = check(log)
    if not result.get("ok"):
        failures.insert(0, f"emulator run failed at step {result.get('failed_step')}: {result.get('error')}")
    for line in re.findall(r".*(?:\[FW\]|\[FLASH\]|otadata: wrote|rst:0x).*", log):
        print(line)
    if failures:
        print("FAIL\n  " + "\n  ".join(failures))
        print(f"logs and screenshots: {out}")
        sys.exit(1)
    print("PASS: OLD -> NEW -> OLD over the SD card")


if __name__ == "__main__":
    main()
