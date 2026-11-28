"""Build the ordinary and comparison apps with the same reference version banner."""
import argparse
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference-root", type=Path, default=Path(__file__).resolve().parents[1] / "panel_reference",
                        help="directory containing the FBF-1 reference runner and build contract")
    parser.add_argument("--out", required=True, type=Path, help="new directory for the two measured images")
    parser.add_argument("--build-dir", required=True, type=Path, help="PlatformIO object directory")
    parser.add_argument("--base-image", required=True, type=Path, help="independently frozen FBF-1 base")
    parser.add_argument("--addr2line", required=True, type=Path)
    parser.add_argument("--jobs", type=int, default=8)
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(args.reference_root.resolve()))
    from build_candidate import clean_commit
    from run import BASE_SOURCE, BANNER, identity, image_hashes, save, verify_linked_source

    source = clean_commit(repo)
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    base = args.base_image.resolve()
    pins = {"base": dict(identity(base, BASE_SOURCE, True, args.addr2line), image=str(base))}
    banner = out / "banner.h"
    banner.write_text(f'#undef CROSSPOINT_VERSION\n#define CROSSPOINT_VERSION "{BANNER}"\n')
    config = out / "pair.ini"
    config.write_text((repo / "platformio.ini").read_text() + f"""
[env:fbf3_wire]
extends = env:default
build_flags =
  ${{env:default.build_flags}}
  -include {shlex.quote(str(banner))}
  -Wl,--defsym=__fbf_source_{source}=0

[env:fbf3_compare]
extends = env:fbf3_wire
build_flags =
  ${{env:fbf3_wire.build_flags}}
  -DXP_FBF_COMPARE=1
""")
    build_dir = args.build_dir.resolve()
    env = dict(os.environ, PLATFORMIO_BUILD_DIR=str(build_dir))
    # The qualification config lives outside the checkout. Bind its inputs to the commit being tagged.
    for directory in ("src", "include", "lib"):
        env[f"PLATFORMIO_{directory.upper()}_DIR"] = str(repo / directory)
    subprocess.run(["pio", "run", "--project-dir", str(repo), "-c", str(config), "-e", "fbf3_wire", "-e",
                    "fbf3_compare", "-j", str(args.jobs)], cwd=repo, env=env, check=True)
    if clean_commit(repo) != source:
        raise ValueError("source changed during the paired build")
    for role, env in (("release", "fbf3_wire"), ("comparison", "fbf3_compare")):
        image = out / role
        image.mkdir()
        for name in ("firmware.bin", "firmware.elf", "partitions.bin", "bootloader.bin"):
            shutil.copy2(build_dir / env / name, image / name)
        # The CLI stages the same stock boot selection data on all three images.
        shutil.copy2(base / "boot_app0.bin", image / "boot_app0.bin")
        verify_linked_source(image, source, args.addr2line)
        save(image / "panel-build.json", {"source": source, "firmware": image_hashes(image)})
        pins[role] = dict(identity(image, source, False, args.addr2line), image=str(image))
    (out / "pins.json").write_text(json.dumps(pins, indent=2) + "\n")


if __name__ == "__main__":
    main()
