"""Bind the unnormalized wire stream to its completed emulator run."""
import hashlib
import json
from pathlib import Path

from flash_image import check_flash


def _digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _observation(folder, expected_flash):
    journal = folder / "emu/run.jsonl"
    journal_hash = hashlib.sha256()
    with journal.open("rb") as stream:
        first = last = stream.readline()
        journal_hash.update(first)
        for last in stream:
            journal_hash.update(last)
    start, end = json.loads(first), json.loads(last)
    if start["type"] != "start" or end["type"] != "end" or not end["ok"]:
        raise ValueError("incomplete wire capture")
    check_flash(start, expected_flash)
    original = Path(start["run_dir"]).parent / "wire.txt"
    plugins = [start["qemu"][i + 1] for i, option in enumerate(start["qemu"]) if option == "-plugin"]
    if sum(f"out={original}" in plugin.split(",")[1:] for plugin in plugins) != 1:
        raise ValueError("journal does not identify the wire observer output")
    return original, {
        "flash_sha256": expected_flash,
        "journal_sha256": journal_hash.hexdigest(),
        "wire_sha256": _digest(folder / "wire.txt"),
    }


def record_wire(folder, expected_flash):
    """Called by the capture producer exactly once after the observer exits."""
    original, observation = _observation(folder, expected_flash)
    if original.resolve() != (folder / "wire.txt").resolve():
        raise ValueError("wire receipt must be written by the original capture")
    with (folder / "wire-receipt.json").open("x") as stream:
        json.dump(observation, stream, indent=2)
        stream.write("\n")


def verify_wire(folder, expected_flash):
    receipt = json.loads((folder / "wire-receipt.json").read_text())
    _, observation = _observation(folder, expected_flash)
    if receipt != observation:
        raise ValueError(f"{folder}: raw wire, run journal or flash differs from capture receipt")
