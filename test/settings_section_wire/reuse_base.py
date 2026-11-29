"""Stage the original stock captures after checking the newly exported stock images."""
import json
from pathlib import Path
import shutil
import sys

from layout import BASE, CASES, IMAGES, read, require


def stage(previous, gates, pins):
    receipt = read(previous / "verified.json")
    require(receipt["base"] == BASE, "wrong stock revision in the retained receipt")
    for board in IMAGES:
        original = receipt["images"][f"{board}/base"]
        rel = Path(board) / "base.json"
        require(original == read(previous / "pins" / rel), "retained capture pin differs from receipt")
        for root in (gates / "pins", pins):
            pin = read(root / rel)
            require({**pin, "recorded_image": original["recorded_image"]} == original,
                    f"{board}: retained capture used a different stock build")
            # Preserve the path the emulator actually recorded in the old run.
            (root / rel).write_text(json.dumps(original, indent=2) + "\n")
    for name in CASES:
        rel = Path("runs") / name / "base"
        shutil.copytree(previous / rel, gates / rel)
    shutil.copytree(previous / "clock-stock", gates / "clock-stock")
    print(f"Reused {len(CASES)} authenticated stock workloads and three Clock controls from {previous}")


if __name__ == "__main__":
    stage(*map(Path, sys.argv[1:]))
