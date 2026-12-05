#!/usr/bin/env python3
"""Feature tests of the shipped X3/X4 firmware in the eink-qemu emulator.

Each test boots the app image on a fresh card with a few books and a sleep
image, drives it with the buttons and checks the screens and the log. Lists
are checked by where the selected row is drawn: one press must move it by one
row. Screenshots of every run are kept under --out for a person to look at.

Every test runs on the X3 machine. The emulator cannot check: X4 and other
screens, Bluetooth (no link layer), USB mass storage, the frontlight, touch,
battery and power, real e-ink refresh and ghosting, and services that need a
server on the internet (OTA download, Calibre, KOReader sync, OPDS). The web
server tests use only the HTTP file API, not WebDAV, the WebSocket upload or UDP
discovery. Real-device testing still applies.

Usage: emu_test.py --firmware crosspoint-x3-x4.bin [--only NAME ...] [--list]
"""

import argparse
import json
import re
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "emu"))
import fixtures  # noqa: E402
import screen  # noqa: E402

TESTS = {}


def test(name, wifi=False, http=None):
    """http(base_url) runs on the host while the emulator runs and returns failures."""

    def register(build):
        TESTS[name] = (build, wifi, http)
        return build

    return register


def press(key):
    """Press a key and wait until the screen has changed and stayed still for a second,
    so a second, late repaint (a double step) is also in the next shot."""
    return [f"press:{key}", "wait-screen:20", "wait-quiet:1"]


def walk(prefix, key, presses):
    steps = [f"shot:{prefix}0"]
    for i in range(1, presses + 1):
        steps += press(key) + [f"shot:{prefix}{i}"]
    return steps


def check_walk(run, prefix, presses, rows=None, up=False, one_page=False):
    """One press moves the selection one row: on, or back to the other end of the
    list (or page) when it wraps. rows: the list length; one_page: every row is
    on screen, so the walk must visit each of them."""
    bands = [screen.highlight(run.shot(f"{prefix}{i}")) for i in range(presses + 1)]
    if None in bands:
        return [f"{prefix}: no selected row in shot {bands.index(None)}"]
    tops = [b[0] for b in bands]
    sign = -1 if up else 1
    moves = [sign * (b - a) for a, b in zip(tops, tops[1:])]
    onward = [m for m in moves if m > 0]
    if not onward:
        return [f"{prefix}: the selection never moved ({tops})"]
    pitch = min(onward)
    failures = [f"{prefix}: press {i + 1} moved {m // pitch} rows ({tops})" for i, m in enumerate(moves) if m > pitch * 1.5]
    if 0 in moves:
        failures.append(f"{prefix}: a press did not move the selection ({tops})")
    if rows and presses >= rows and tops[rows] != tops[0]:
        failures.append(f"{prefix}: {rows} presses did not come back to the same row ({tops})")
    # A steady two-row step looks like a list of half the rows with a double pitch.
    if one_page and len(set(tops[:rows])) != rows:
        failures.append(f"{prefix}: {rows} presses did not visit {rows} rows ({tops})")
    return failures


class Run:
    def __init__(self, out, result):
        self.out, self.result = out, result
        self.log = (out / "log.txt").read_text(errors="replace") if (out / "log.txt").exists() else ""

    def shot(self, name):
        return self.out / "shots" / f"{name}.png"

    def hash(self, name):
        """The shot's pixel digest from the run record."""
        for line in (self.out / "run.jsonl").read_text().splitlines():
            record = json.loads(line)
            if record.get("step") == "shot" and record.get("name") == name:
                return record["pixels_sha256"]
        return None


HOME = ["ready", "wait-quiet:2"]
# Home rows with no book opened yet: Browse files, Library, File transfer, Settings.
HOME_ROWS = 4


@test("home")
def home_test():
    steps = HOME + walk("down", "down", HOME_ROWS) + walk("up", "up", HOME_ROWS)

    def check(run):
        down = check_walk(run, "down", HOME_ROWS, HOME_ROWS, one_page=True)
        return down + check_walk(run, "up", HOME_ROWS, HOME_ROWS, up=True, one_page=True)

    return steps, check


def walks(lists):
    """Steps and a check for several lists in one run: (prefix, rows) each, with the
    steps to reach the list before it and to leave it after."""
    steps, checks = [], []
    for prefix, rows, enter, leave in lists:
        steps += enter + walk(prefix, "down", rows) + walk(f"{prefix}-up", "up", rows) + leave
        checks.append((prefix, rows))

    def check(run):
        failures = []
        for prefix, rows in checks:
            failures += check_walk(run, prefix, rows, rows) + check_walk(run, f"{prefix}-up", rows, rows, up=True)
        return failures

    return steps, check


# Settings categories and their rows on X3: System, Display, Reader, Controls,
# Library, Connections. A row added to a category changes its count here.
SETTINGS = HOME + press("up") + press("confirm")
CATEGORIES = [("system", 7), ("display", 11), ("reader", 7), ("controls", 8), ("library", 3), ("connections", 5)]
# Display -> Sleep screen: Dark, Light, Custom, Cover, Cover + Custom, None,
# Quick resume, Transparent, Cover + Transparent.
SLEEP_CHOICES = 9


@test("settings")
def settings_test():
    lists = [("root", len(CATEGORIES), SETTINGS, [])]
    for i, (name, rows) in enumerate(CATEGORIES):
        lists.append((name, rows, press("confirm"), press("back") + press("down")))
    lists.append(("sleep-choices", SLEEP_CHOICES, press("down") + press("confirm") + press("confirm"), []))
    return walks(lists)


def sleep_with(choice):
    """Display -> Sleep screen -> choice, back Home, then hold Power to sleep."""
    steps = SETTINGS + press("down") + press("confirm") + press("confirm")
    steps += press("down") * choice + press("confirm") + press("back") + press("back")
    return steps + ["press:power:2000", "wait-screen:30", "wait-quiet:2", "shot:sleep"]


def check_half_dark(run):
    """The card's /sleep/half.bmp is black on top and white below."""
    top = screen.darkness(run.shot("sleep"), (0, 60, 528, 300))
    bottom = screen.darkness(run.shot("sleep"), (0, 460, 528, 300))
    if top < 0.9 or bottom > 0.5:
        return [f"sleep screen is not /sleep/half.bmp: dark {top:.2f} on top, {bottom:.2f} below"]
    return []


@test("sleep-custom")
def sleep_custom_test():
    return sleep_with(2), check_half_dark


@test("sleep-transparent")
def sleep_transparent_test():
    # Transparent draws the image over the screen: its black half covers Home.
    return sleep_with(7), check_half_dark


def reading(prefix):
    """Turn two pages on and one back."""
    steps = [f"shot:{prefix}1"] + press("down") + [f"shot:{prefix}2"] + press("down") + [f"shot:{prefix}3"]
    return steps + press("up") + [f"shot:{prefix}back"]


def check_reading(run, prefix):
    pages = [run.hash(f"{prefix}{i}") for i in (1, 2, 3)]
    failures = []
    if len(set(pages)) != 3:
        failures.append(f"{prefix}: a page turn did not change the page")
    if run.hash(f"{prefix}back") != pages[1]:
        failures.append(f"{prefix}: turning back did not show the previous page again")
    return failures


# Home -> Browse files: books, sleep. In books: book (EPUB), note (TXT).
BOOKS = HOME + press("confirm") + press("confirm")


@test("files")
def files_test():
    root = HOME + press("confirm") + walk("root", "down", 2) + walk("root-up", "up", 2)
    steps = root + press("confirm") + walk("books", "down", 2) + walk("books-up", "up", 2)

    def check(run):
        failures = []
        for prefix in ("root", "books"):
            failures += check_walk(run, prefix, 2, 2, one_page=True)
            failures += check_walk(run, f"{prefix}-up", 2, 2, up=True, one_page=True)
        return failures

    return steps, check


@test("epub")
def epub_test():
    steps = BOOKS + ["press:confirm", "timeout:120", "wait-screen:90", "wait-quiet:3"] + reading("epub")
    return steps, lambda run: check_reading(run, "epub")


@test("txt")
def txt_test():
    steps = BOOKS + press("down") + ["press:confirm", "timeout:120", "wait-screen:90", "wait-quiet:3"] + reading("txt")
    return steps, lambda run: check_reading(run, "txt")


# Home -> File transfer -> Join a network: the device restarts into network mode
# and scans. The emulator's access point list: PICSimLabWifi, Espressif,
# MasseyWifi, then the hidden network row.
WIFI_LIST = HOME + press("down") + press("down") + ["press:confirm", "wait-screen:20", "press:confirm"]
WIFI_LIST += ["timeout:120", "wait-quiet:8"]
WIFI_ROWS = 4


@test("wifi-list", wifi=True)
def wifi_list_test():
    # Twice round: a paint/input race can skip a row on only some presses.
    steps = WIFI_LIST + walk("down", "down", WIFI_ROWS * 2) + walk("up", "up", WIFI_ROWS * 2)

    def check(run):
        rows, presses = WIFI_ROWS, WIFI_ROWS * 2
        down = check_walk(run, "down", presses, rows, one_page=True)
        return down + check_walk(run, "up", presses, rows, up=True, one_page=True)

    return steps, check


def http_round_trip(base):
    """Wait for the device to join the saved network, then use the web server's file API."""

    def call(path, data=None, headers=None):
        request = urllib.request.Request(base + path, data=data, headers=headers or {})
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.read()

    deadline = time.time() + 150
    while True:
        try:
            status = json.loads(call("/api/status"))
            break
        except OSError:
            if time.time() > deadline:
                return ["the web server never answered /api/status"]
            time.sleep(3)
    failures = [] if status.get("mode") == "STA" else [f"not joined to the network: {status}"]
    body = "emulator upload \ud55c\uae00\n".encode() * 200
    boundary = "emu-test-boundary"
    form = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="up.txt"\r\n'
            "Content-Type: text/plain\r\n\r\n").encode() + body + f"\r\n--{boundary}--\r\n".encode()
    form_type = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
    plain_form = {"Content-Type": "application/x-www-form-urlencoded"}
    try:
        call("/upload?path=" + urllib.parse.quote("/books"), form, form_type)
        names = [f.get("name") for f in json.loads(call("/api/files?path=" + urllib.parse.quote("/books")))]
        if "up.txt" not in names:
            failures.append(f"uploaded file not listed: {names}")
        if call("/download?path=" + urllib.parse.quote("/books/up.txt")) != body:
            failures.append("downloaded file differs from the upload")
        call("/delete", ("paths=" + urllib.parse.quote(json.dumps(["/books/up.txt"]))).encode(), plain_form)
        names = [f.get("name") for f in json.loads(call("/api/files?path=" + urllib.parse.quote("/books")))]
        if "up.txt" in names:
            failures.append("deleted file is still listed")
    except OSError as error:
        failures.append(f"file API failed: {error}")
    return failures


# Home -> File transfer -> Join a network, with PICSimLabWifi (open) saved on the
# card: the device joins it and starts the web server. The run waits while the
# host talks to it.
@test("wifi-web", wifi=True, http=http_round_trip)
def wifi_web_test():
    steps = HOME + press("down") + press("down") + ["press:confirm", "wait-screen:20", "press:confirm"]
    return steps + ["timeout:240", "wait:200", "shot:web"], lambda run: []


def guarded(http, base):
    """A crash in the host-side check is a failure, not a silent pass."""
    try:
        return http(base)
    except Exception as error:  # noqa: BLE001
        return [f"http check crashed: {error!r}"]


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def run_once(args, name, steps, wifi, out, http=None):
    if out.exists():
        shutil.rmtree(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    script = out.parent / f"{name}.steps"
    script.write_text("\n".join(steps) + "\n")
    command = [args.cli, "run", str(args.firmware), "--machine", "x3", "--partitions", str(args.partitions)]
    command += ["--elf", "none", "--script", str(script), "--out", str(out), "-q"]
    command += [arg for d in ("books", "sleep") for arg in ("--put", f"{args.card}/{d}")]
    env = dict(os.environ)
    if wifi:
        command.append("--wifi")
    if http:
        command += ["--put", f"{args.card}/.crosspoint"]
        port = free_port()
        env["X4NET"] = f"-nic user,model=esp32_wifi,hostfwd=tcp:127.0.0.1:{port}-:80"
    if args.qemu:
        command += ["--qemu", str(args.qemu)]
    live = []
    with open(f"{out}.stdout", "w") as stdout:
        emulator = subprocess.Popen(command, stdout=stdout, stderr=subprocess.STDOUT, env=env)
        if http:
            worker = threading.Thread(target=lambda: live.extend(guarded(http, f"http://127.0.0.1:{port}")))
            worker.start()
        emulator.wait()
        if http:
            worker.join()
    records = (out / "run.jsonl").read_text().splitlines() if (out / "run.jsonl").exists() else []
    result = json.loads(records[-1]) if records else {"ok": False, "error": "no run record"}
    return result, live


def run_test(args, name):
    build, wifi, http = TESTS[name]
    steps, check = build()
    for attempt in range(1, args.attempts + 1):
        out = args.out / name
        result, live = run_once(args, name, steps, wifi, out, http)
        # The guest clock sometimes stalls on a busy host; that is not a firmware failure.
        if "guest clock did not advance" not in str(result.get("error")):
            break
    run = Run(out, result)
    failures = []
    if not result.get("ok"):
        failures.append(f"emulator run failed at step {result.get('failed_step')}: {result.get('error')}")
    else:
        failures += check(run)
    return name, failures + live, attempt


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--firmware", type=Path, help="app image for X3/X4 (gh_release firmware.bin)")
    parser.add_argument("--partitions", type=Path, default=Path("partitions.csv"))
    parser.add_argument("--cli", default="eink-qemu")
    parser.add_argument("--qemu", type=Path, help="directory with qemu-system-riscv32")
    parser.add_argument("--out", type=Path, default=Path("emu-test-out"))
    parser.add_argument("--only", nargs="+", choices=sorted(TESTS), help="run only these tests")
    parser.add_argument("--jobs", type=int, default=1, help="tests to run at once")
    parser.add_argument("--attempts", type=int, default=3, help="reruns after an emulator clock stall")
    parser.add_argument("--list", action="store_true", help="list the tests and exit")
    args = parser.parse_args()
    screen.self_test()
    if args.list:
        print("\n".join(TESTS))
        return
    if not args.firmware:
        parser.error("--firmware is required")
    args.firmware, args.partitions, args.out = args.firmware.resolve(), args.partitions.resolve(), args.out.resolve()
    args.card = fixtures.card(Path(tempfile.mkdtemp(prefix="emu-card-")))

    names = args.only or list(TESTS)
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        results = list(pool.map(lambda n: run_test(args, n), names))
    failed = 0
    for name, failures, attempts in results:
        note = f" (attempt {attempts})" if attempts > 1 else ""
        print(f"{'FAIL' if failures else 'PASS'} {name}{note}")
        for failure in failures:
            print(f"  {failure}")
        failed += bool(failures)
    print(f"{len(results) - failed}/{len(results)} passed; screenshots and logs in {args.out}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
