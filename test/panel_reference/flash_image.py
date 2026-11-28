"""Check the booted flash image using the emulator CLI's offline composer."""
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile


def composed_sha256(firmware, machine, cli=None):
    with tempfile.TemporaryDirectory() as directory:
        flash = Path(directory) / "flash.bin"
        subprocess.run([cli or os.environ.get("EINK_CLI", "eink-qemu"), "flash", "--machine", machine,
                        firmware, flash], check=True, stdout=subprocess.DEVNULL)
        with flash.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()


def check_flash(start, expected):
    if start["flash"].get("sha256") != expected:
        raise ValueError("recorded flash digest differs from the independently composed image")
