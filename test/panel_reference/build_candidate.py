"""Build and identify the default X3 candidate from a clean reader checkout."""
import argparse
import json
import os
from pathlib import Path
import shlex
import subprocess

from run import BANNER, image_hashes, save, verify_linked_source


def clean_commit(repo):
    status = subprocess.check_output(["git", "status", "--porcelain", "--ignore-submodules=none",
                                      "--untracked-files=normal"], cwd=repo, text=True)
    if status:
        raise ValueError("candidate build needs a clean source checkout:\n" + status)
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()


def build(repo, out, addr2line, *, extra_flags=()):
    source = clean_commit(repo)
    header = out / "banner.h"
    flags = f"-include {shlex.quote(str(header))} -Wl,--defsym=__fbf_source_{source}=0"
    if extra_flags:
        flags += " " + shlex.join(extra_flags)
    build_dir = out / "build"
    env = {**os.environ, "PLATFORMIO_BUILD_DIR": str(build_dir), "PLATFORMIO_BUILD_FLAGS": flags}
    config = subprocess.check_output(["pio", "project", "config", "--json-output"], cwd=repo, env=env, text=True)
    settings = dict(dict(json.loads(config))["platformio"])
    # Core omits unset defaults. Check its effective paths before pinning them for the build.
    for directory in ("src", "include", "lib"):
        key = directory + "_dir"
        expected = repo / directory
        actual = (repo / settings.get(key, directory)).resolve()
        if actual != expected:
            raise ValueError(f"candidate {key} resolves to {actual}, expected {expected}")
        env["PLATFORMIO_" + key.upper()] = str(expected)
    out.mkdir(parents=True, exist_ok=False)
    header.write_text(f'#undef CROSSPOINT_VERSION\n#define CROSSPOINT_VERSION "{BANNER}"\n')
    subprocess.check_call(["pio", "run", "-e", "default"], cwd=repo, env=env)
    if clean_commit(repo) != source:
        raise ValueError("source commit changed during build")
    firmware = build_dir / "default"
    verify_linked_source(firmware, source, addr2line)
    save(firmware / "panel-build.json", {"source": source, "firmware": image_hashes(firmware)})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="reader checkout to build")
    parser.add_argument("--out", type=Path, required=True, help="new PlatformIO build directory")
    parser.add_argument("--addr2line", type=Path, default="riscv32-esp-elf-addr2line")
    args = parser.parse_args()
    build(args.repo.resolve(), args.out.resolve(), args.addr2line)
