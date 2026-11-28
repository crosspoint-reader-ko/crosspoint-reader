"""Bind each completed FBF-2 wire capture to its workload's independent clock log."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path

import reference
from extended_policy import WORKLOADS, roles


def segment(rows):
    return {"frames": len(rows), "sha256": hashlib.sha256(("\n".join(rows) + "\n").encode()).hexdigest()}


def delivery_summary(wire, clock_lines, events, command):
    rows, _, triggers = reference.wire(wire, command)
    clocks = [line.split() for line in clock_lines if line.startswith("CS ")]
    indices = []
    for index, row in enumerate(rows):
        if row == "RESET":
            continue
        _, length, digest = row.split()
        if int(length) == 0:
            continue
        clock_index = len(indices)
        if clock_index >= len(clocks) or clocks[clock_index][4:6] != [length, digest]:
            raise ValueError(f"{wire}: clock observer differs at delivered record {index}")
        indices.append(index)
    if len(indices) != len(clocks):
        raise ValueError(f"{wire}: extra CS records in clock observer")

    info = {"all": segment(rows), "triggers": triggers, "intervals": len(rows) - rows.count("RESET"),
            "empty": sum(row.startswith("- 0 ") for row in rows)}
    marks = {e["name"]: e["guest_ms"] for e in events if e.get("step") == "mark"}
    if "sequence-start" in marks:
        window = [i for i, c in zip(indices, clocks)
                  if marks["sequence-start"] <= int(c[10]) / 16000 < marks["sequence-end"]]
        if not window:
            raise ValueError(f"{wire}: empty marked sequence")
        info["session"] = segment(rows[window[0]:window[-1] + 1])
    return info


def check_capture(directory, case, expected):
    wire = directory / "delivered.txt.gz"
    with gzip.open(directory / "emu-run.jsonl.gz", "rt") as run, gzip.open(directory / "wire.log.gz", "rt") as clock:
        actual = delivery_summary(wire, clock, (json.loads(line) for line in run), 0x20 if case == "x4" else 0x12)
    if actual != expected:
        raise ValueError(f"{wire}: delivered stream differs from role manifest")


def check_package(package):
    matrix = json.loads((package / "results/matrix.json").read_text())
    if set(matrix) != WORKLOADS:
        raise ValueError("incomplete workload inventory")
    for case in sorted(WORKLOADS):
        scenarios = matrix[case]["scenarios"]
        if case == "rapid" and not scenarios:
            for side in ("base", "final"):
                with gzip.open(package / "raw" / side / case / "emu-run.jsonl.gz", "rt") as run:
                    end = json.loads(run.readlines()[-1])
                if end["type"] == "end" and end["ok"] is False:
                    break
            else:
                raise ValueError("missing completed rapid pair")
            continue
        if set(scenarios) != set(roles(case)):
            raise ValueError(f"{case}: missing or unexpected capture role")
        for label, pair in roles(case).items():
            scenario = scenarios[label]
            for side, role in zip(("base", "final"), pair):
                check_capture(package / "raw" / role / case, case, scenario["delivered"][side])

    board = json.loads((package / "results/plain-x4.json").read_text())
    for side in ("base", "final"):
        check_capture(package / "raw/plain-x4" / side / "x4", "x4", board["wire"][side])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    check_package(parser.parse_args().package)
