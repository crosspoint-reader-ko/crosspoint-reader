"""A band must reject each allocator family even when the allocation succeeds."""
import resource
import signal
import subprocess
import sys

resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

for family, diagnostic in (
    ("malloc", b"C allocation"),
    ("new", b"C++ allocation"),
    ("nothrow-array", b"C++ allocation"),
    ("rust", b"Rust heap request"),
):
    result = subprocess.run([sys.argv[1], family], capture_output=True)
    if result.returncode != -signal.SIGABRT or diagnostic not in result.stderr:
        raise SystemExit(f"{family}: exit {result.returncode}, stderr {result.stderr!r}")
