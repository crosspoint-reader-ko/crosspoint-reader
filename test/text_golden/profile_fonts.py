"""Compare full frame bytes and the ordered allocation trace from the same cold font state."""
import gzip
from pathlib import Path
import subprocess
import sys
import tempfile

binary, profile, backend, font = sys.argv[1:]
if backend == "vector":
    def capture(mode):
        return subprocess.run([binary, profile, mode, font], capture_output=True, check=True).stdout
    for suffix in ("", "-clipped"):
        if capture("base" + suffix) != capture("decline" + suffix):
            raise SystemExit(f"{profile}{suffix}: buffered pixels or allocation sequence changed")
else:
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "public.cpfont"
        path.write_bytes(gzip.decompress(Path(font).read_bytes()))
        subprocess.run([binary, profile, "sd", path], check=True)
