"""Compare independent X3 uploads and decoded screens and require the expected render path."""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from PIL import Image

TURNS = {"kr": 14, "en": 7, "small": 12, "bench": 12, "kern": 12, "capacity": 2}


def check(condition, detail):
    if not condition:
        raise ValueError(detail)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def inspect(folder, turns):
    writes = []
    events = Counter()
    for line in (folder / "strips.log").read_text().splitlines():
        if line.startswith("TRACE "):
            _, page, phase, action = line.split()
            events[int(page), int(phase), action] += 1
        elif line[:1].isdigit():
            page, phase, command, length, _ = line.split()
            writes.append((int(page), int(phase), command, int(length)))
    expected = [(page, phase, cmd, length) for page in range(1, turns + 2)
                for phase, cmd in ((3, "10"), (4, "13"))
                for length in (7920,) * 6 + (4752,)]
    check(writes == expected, (folder, "upload order or length"))
    raws = {f"{page:03}-{cmd}.raw" for page in range(1, turns + 2) for cmd in ("10", "13")}
    check({p.name for p in folder.glob("*.raw")} == raws, (folder, "plane inventory"))
    planes = {}
    for name in sorted(raws):
        data = (folder / name).read_bytes()
        check(len(data) == 52272, (folder, name, len(data)))
        planes[name] = digest(data)
    shots = folder / "emu/shots"
    names = {f"turn-{i}.png" for i in range(1, turns + 1)}
    check({p.name for p in shots.glob("*.png")} == names, (folder, "screen inventory"))
    frames = {}
    for name in sorted(names):
        with Image.open(shots / name) as im:
            check(im.size == (528, 792), (folder, name, im.size))
            frames[name] = digest(im.convert("L").tobytes())
    return planes, frames, events


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("baseline")
    parser.add_argument("candidate")
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    result = {}
    for case, turns in TURNS.items():
        base = inspect(args.root / f"{args.baseline}-{case}-capture", turns)
        planes, frames, events = inspect(args.root / f"{args.candidate}-{case}-capture", turns)
        check(base[:2] == (planes, frames), (case, "pixels"))
        expected = Counter()
        for page in range(1, turns + 2):
            if page > 1:
                expected[page, 2, "prepare"] = 1
            action = "fallback" if page == 1 or case == "capacity" else "replay"
            for phase in (3, 4):
                expected[page, phase, action] = 7
        check(events == expected, (case, "path", events - expected, expected - events))
        result[case] = {
            "plane_sha256": planes,
            "decoded_frame_sha256": frames,
            "trace": [[p, h, k, n] for (p, h, k), n in sorted(events.items())],
        }
    args.manifest.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
