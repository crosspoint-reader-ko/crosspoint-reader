"""Check two late UC8253 recovery paths from live emulator strip and frame captures."""

import argparse
from collections import defaultdict
from pathlib import Path

from PIL import Image


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def read_trace(folder):
    events = defaultdict(list)
    writes = []
    for line in (folder / "strips.log").read_text().splitlines():
        fields = line.split()
        if fields[0].isdigit():
            page, phase, command, size, _ = fields
            writes.append((int(page), int(phase), command, int(size)))
        else:
            tag, page, *args = fields
            events[int(page), tag].append(args)
    return events, writes


def check(baseline, candidate, scenario):
    _, reference = read_trace(baseline)
    events, writes = read_trace(candidate)
    double_failure = scenario == "twice"
    pages_with_planes = range(1, 2 if double_failure else 9)
    expected = [
        (page, phase, command, n)
        for page in pages_with_planes
        for phase, command in ((3, "10"), (4, "13"))
        for n in (7920,) * 6 + (4752,)
    ]
    require(reference == writes == expected, "gray upload order or strip length")
    for page in range(2, 9):
        for tag in ("PLAN", "RELEASE"):
            require(events[page, tag] == [[]], (page, tag, events[page, tag]))
        trace = events[page, "TRACE"]
        if scenario == "late":
            hits = events[page, "LATE"]
            require(len(hits) == 1 and int(hits[0][0]) > 0, (page, "partial strip", hits))
            require(events[page, "RECOVER"] == [["0", "0"]], (page, "scratch clear and plan release"))
            expected_trace = [["2", "prepare"], ["3", "replay"]]
        else:
            require(events[page, "SCRATCH"] == [["1", "1"], ["2", "0"]], (page, "scratch retry"))
            expected_trace = [["2", "prepare"]]
        if double_failure:
            # The final ordinary BW repaint follows allocation failure.
            require(trace == expected_trace + [["3", "fallback"]], (page, trace))
        else:
            expected_trace.extend([[str(phase), "fallback"] for phase in (3, 4) for _ in range(7)])
            require(trace == expected_trace, (page, trace))

    names = {f"{p:03}-{cmd}.raw" for p in pages_with_planes for cmd in ("10", "13")}
    frames = {f"turn-{i}.png" for i in range(1, 8)}
    for folder in (baseline, candidate):
        require({p.name for p in folder.glob("*.raw")} == names, (folder, "plane inventory"))
        require({p.name for p in (folder / "emu/shots").glob("*.png")} == frames, (folder, "frame inventory"))
    for name in names:
        plane = (baseline / name).read_bytes()
        require(len(plane) == 52272 and plane == (candidate / name).read_bytes(), name)
    for name in frames:
        with Image.open(baseline / "emu/shots" / name) as a, Image.open(candidate / "emu/shots" / name) as b:
            require(a.size == b.size == (528, 792) and a.convert("L").tobytes() == b.convert("L").tobytes(), name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", choices=("late", "scratch", "twice"))
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    check(args.baseline, args.candidate, args.scenario)
