"""Prove the popup differential detects a progress fill bound to the wrong native rows."""
import os
import re
import subprocess
import sys
import tempfile

with tempfile.TemporaryDirectory() as work:
    broken = subprocess.run([sys.argv[1]], cwd=work, capture_output=True, text=True,
                            env={**os.environ, "POPUP_PROGRESS_IGNORE_STRIP_ORIGIN": "1"})
if broken.returncode == 0 or not re.search(r"pixel mismatch at band row [1-9]\d*, offset \d+", broken.stderr):
    sys.exit(f"expected the misplaced progress fill to fail a band comparison: {broken!r}")
