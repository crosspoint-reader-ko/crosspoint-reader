"""Check the fixed X3 owner inventory against frozen full-buffer SHA-256 values."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

SCREENS = (
    "Boot", "Crash", "StartupMessage", "Keyboard", "SettingsRoot", "NetworkModes", "Confirmation",
    "About", "Bluetooth", "Remap", "Clock", "Clock sync", "Home button", "Keyboard layouts",
    "KOReader", "Language", "Status bar", "Timezone",
)
EXPECTED = {f"{screen}-{rotation}-{polarity}" for screen in SCREENS for rotation in range(4) for polarity in range(2)}
GOLDEN = Path(__file__).with_name("owner_pixels.json")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app")
    parser.add_argument("settings")
    parser.add_argument("boot")
    parser.add_argument("--record", action="store_true", help="Replace the frozen full-buffer hashes after reviewing the base painter.")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="fbf-owner-") as folder:
        env = dict(os.environ, FBF_TEST_REFERENCES=folder)
        for command in ([args.boot], [args.settings], *([args.app, str(i)] for i in range(6))):
            subprocess.run(command, env=env, check=True)
        hashes = {}
        for path in Path(folder).glob("*.bin"):
            pixels = path.read_bytes()
            if len(pixels) != 99 * 528:
                raise SystemExit(f"Wrong X3 frame size for {path.name}")
            hashes[path.stem] = hashlib.sha256(pixels).hexdigest()
    if set(hashes) != EXPECTED:
        raise SystemExit(f"Missing {sorted(EXPECTED - hashes.keys())}, unexpected {sorted(hashes.keys() - EXPECTED)}")
    if args.record:
        GOLDEN.write_text(json.dumps(hashes, sort_keys=True, indent=2) + "\n")
    elif hashes != json.loads(GOLDEN.read_text()):
        reference = json.loads(GOLDEN.read_text())
        raise SystemExit(f"Frozen owner pixels disagree: {sorted(k for k in EXPECTED if hashes[k] != reference.get(k))}")
    print(f"{len(SCREENS)} X3 screens, {len(hashes)} legacy full frames, 32 matching bands per update including the final row")

if __name__ == "__main__":
    main()
