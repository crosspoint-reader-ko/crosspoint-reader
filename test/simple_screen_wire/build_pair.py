"""Identify both FBF-3 builds using the shared candidate builder and the frozen X3 base."""
import argparse
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "test/panel_reference"))
from build_candidate import build, clean_commit
from run import BASE_SOURCE, identity


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path, help="new directory for builds and measured images")
    parser.add_argument("--base-image", required=True, type=Path, help="independently frozen FBF-1 base")
    parser.add_argument("--addr2line", required=True, type=Path)
    args = parser.parse_args()
    source = clean_commit(ROOT)
    base = args.base_image.resolve()
    out = args.out.resolve()
    pins = {"base": dict(identity(base, BASE_SOURCE, True, args.addr2line), image=str(base))}
    out.mkdir(parents=True, exist_ok=False)
    for role, flags in (("release", ()), ("comparison", ("-DXP_FBF_COMPARE=1",))):
        build_root = out / (role + "-build")
        build(ROOT, build_root, args.addr2line, extra_flags=flags)
        image = build_root / "build/default"
        shutil.copy2(base / "boot_app0.bin", image / "boot_app0.bin")
        (out / role).symlink_to(image.relative_to(out), target_is_directory=True)
        pins[role] = dict(identity(image, source, False, args.addr2line), image=str(image))
    (out / "pins.json").write_text(json.dumps(pins, indent=2) + "\n")


if __name__ == "__main__":
    main()
