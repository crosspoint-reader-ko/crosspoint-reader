"""Read a whole-run X3 FIFO trace and reconstruct large heap lifetimes across guest resets."""
import argparse
import gzip
import json
import re
import struct
import subprocess
from collections import Counter
from bisect import bisect_right
from functools import cache
from itertools import zip_longest
from pathlib import Path


def wire(path):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt") as stream:
        rows = stream.read().splitlines()
    if rows[-1:] != ["END"] or not rows[0].startswith("RESET "):
        raise ValueError(f"{path}: missing reset or incomplete capture")
    frames = []
    resets = []
    triggers = 0
    for line in rows[:-1]:
        if line.startswith("RESET "):
            resets.append(int(line.split()[1]))
            frames.append("RESET")
            continue
        if not re.fullmatch(r"(-|(?:[0-9a-f]{2})+) [0-9]+ [0-9a-f]{64}", line):
            raise ValueError(f"{path}: invalid record {line!r}")
        commands, size, digest = line.split()
        if commands != "-":
            octets = bytes.fromhex(commands)
            if len(octets) > int(size):
                raise ValueError(f"{path}: invalid command length")
            triggers += octets.count(0x12)
        frames.append(line)
    if not triggers:
        raise ValueError(f"{path}: no display refresh")
    return frames, resets, triggers


def compare(first, second):
    base, _, triggers = wire(first)
    tip, _, _ = wire(second)
    for index, (old, new) in enumerate(zip_longest(base, tip)):
        if old != new:
            raise ValueError(f"first difference at record {index}: {old} -> {new}")
    print(f"{len(base) - base.count('RESET')} CS frames equal, {triggers} refresh triggers")


def allocations(path, resets, symbolize, panel_bytes=52272):
    live = {}
    events = []
    record = struct.Struct("<HHIIIQ")
    epoch = 0
    with path.open("rb") as stream:
        if stream.read(8) != b"HTRC\x02\x00\x00\x00":
            raise ValueError("expected eink-qemu HTRC v2")
        for seq in range(1, 1 << 63):
            header = stream.read(record.size)
            if not header:
                break
            kind, depth, address, size, old, timestamp = record.unpack(header)
            if kind not in (1, 2, 3) or depth > 64:
                raise ValueError(f"invalid heap event {seq}")
            stack = struct.unpack("<" + "I" * depth, stream.read(depth * 4))
            current = bisect_right(resets, timestamp)
            if not current or current < epoch:
                raise ValueError(f"invalid reset clock at event {seq}")
            if current != epoch:
                for event in live.values():
                    event["end"] = "reset"
                live.clear()
                epoch = current
            if kind in (2, 3):
                previous = live.pop(address if kind == 2 else old, None)
                if previous:
                    previous.update(end="free" if kind == 2 else "realloc", end_event=seq)
            if kind != 2 and address in live:
                raise ValueError(f"live address reused at event {seq}")
            # The existing toolbar preserves a full plane in six 8 KB pieces and a tail.
            # Keep their individual lifetimes as well as every large single allocation.
            chunk = (kind != 2 and size in (8000, panel_bytes % 8000)
                     and "GfxRenderer::storeBwBuffer()" in symbolize(stack))
            if kind != 2 and (chunk or 2 * size >= panel_bytes):
                frames = symbolize(stack)
                if chunk:
                    owner = "B/W backup chunk"
                elif "freeink::FreeInkDisplay::begin()" in frames:
                    owner = "panel framebuffer"
                elif any("xp_core::png::Decoder>::with_scratch" in frame for frame in frames):
                    owner = "PNG decoder scratch"
                else:
                    owner = "other (see allocation stack)"
                event = dict(epoch=epoch, start_event=seq, size=size, address=hex(address),
                             stack=frames, owner=owner, end="live-at-end")
                events.append(event)
                live[address] = event
    if epoch != len(resets):
        raise ValueError("heap trace did not span all resets")
    return events


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="mode", required=True)
    pack = sub.add_parser("pack")
    pack.add_argument("trace", type=Path)
    pack.add_argument("output", type=Path)
    diff = sub.add_parser("compare")
    diff.add_argument("base", type=Path)
    diff.add_argument("candidate", type=Path)
    heap = sub.add_parser("heap")
    for key in ["wire", "events", "elf", "addr2line"]:
        heap.add_argument("--" + key, required=True, type=Path)
    heap.add_argument("--permanent", type=int, choices=[0, 1], required=True)
    heap.add_argument("--baseline-scenario", choices=sorted(s.stem for s in Path(__file__).with_name("scenarios").glob("*.txt")))
    args = p.parse_args()
    if args.mode == "pack":
        frames, _, _ = wire(args.trace)
        data = "\n".join("RESET 0" if frame == "RESET" else frame for frame in frames) + "\nEND\n"
        args.output.write_bytes(gzip.compress(data.encode(), mtime=0))
        return
    if args.mode == "compare":
        compare(args.base, args.candidate)
        return
    _, resets, _ = wire(args.wire)

    @cache
    def symbolize(stack):
        if not stack:
            raise ValueError("missing allocation stack")
        cmd = [args.addr2line, "-fCe", args.elf, *(hex(pc - 1) for pc in stack)]
        return subprocess.check_output(cmd, text=True).splitlines()[::2]

    events = allocations(args.events, resets, symbolize)
    print(json.dumps(events, indent=2))
    for epoch in range(1, len(resets) + 1):
        permanent = [e for e in events if e["epoch"] == epoch and e["end"] in ("reset", "live-at-end")]
        if len(permanent) != args.permanent:
            raise SystemExit(f"epoch {epoch}: {len(permanent)} large allocations survived")
        if permanent and (permanent[0]["size"] != 52272 or
                          "freeink::FreeInkDisplay::begin()" not in permanent[0]["stack"]):
            raise SystemExit(f"epoch {epoch}: unexpected permanent owner or size")

    if args.baseline_scenario:
        expected = Counter()
        if args.baseline_scenario == "toolbar":
            expected.update({("B/W backup chunk", 8000): 6, ("B/W backup chunk", 4272): 1})
        if args.baseline_scenario == "image":
            expected[("PNG decoder scratch", 32768)] = 1
        actual = Counter()
        for e in events:
            if e["end"] in ("free", "realloc"):
                actual[e["owner"], e["size"]] += 1
        if actual != expected:
            raise SystemExit(f"temporary allocation inventory differs: {actual} vs {expected}")


if __name__ == "__main__":
    main()
