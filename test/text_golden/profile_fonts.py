"""Compare cold allocation sequences and buffered pixels on every profile orientation."""
import gzip
import io
from pathlib import Path
import re
import subprocess
import sys
import tempfile


def records(raw, profile, mode):
    stream = io.BytesIO(raw)
    result = []
    expected_bytes = 768 * 552 // 8 if profile == "eego_a4" else 800 * 480 // 8
    refusal = int("decline" in mode)
    published = int(mode == "owner-decline")
    refreshed = int(mode.startswith("owner-"))
    for rotation in range(4):
        for polarity in range(2):
            trace = re.fullmatch(rb"TRACE ([0-9]+)\n", stream.readline())
            if not trace or not 0 < int(trace[1]) <= 16384:
                raise ValueError(f"{profile}/{mode}/{rotation}/{polarity}: missing cold allocation trace")
            requests = [stream.readline() for _ in range(int(trace[1]))]
            if not all(re.fullmatch(rb"[Nnmcr] [0-9]+ [0-9]+\n", row) for row in requests):
                raise ValueError("Invalid allocation record")
            header = (f"FRAME {profile} {mode} {rotation} {polarity} {expected_bytes} "
                      f"{refusal} {published} {refreshed}\n")
            if stream.readline() != header.encode():
                raise ValueError(f"Missing or invalid frame/refusal/publication record: {header.rstrip()}")
            frame = stream.read(expected_bytes)
            if len(frame) != expected_bytes or len(set(frame)) < 2:
                raise ValueError("Truncated or unpainted frame")
            result.append((requests, frame))
    if stream.read(1):
        raise ValueError("Unexpected trailing capture data")
    return result


def main(binary, profile, backend, font):
    if backend == "vector":
        def capture(mode):
            output = subprocess.check_output([binary, profile, mode, font])
            return records(output, profile, mode)

        for base, decline in (("base", "decline"), ("base-clipped", "decline-clipped"), ("owner-base", "owner-decline")):
            oracle = capture(base)
            candidate = capture(decline)
            for index, ((requests, pixels), (actual_requests, actual_pixels)) in enumerate(zip(oracle, candidate)):
                case = f"{profile}/{decline}/{index // 2}/{index % 2}"
                if actual_requests != requests:
                    raise SystemExit(f"{case}: cold allocation sequence changed")
                if actual_pixels != pixels:
                    raise SystemExit(f"{case}: frame bytes changed")
    else:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "public.cpfont"
            path.write_bytes(gzip.decompress(Path(font).read_bytes()))
            subprocess.run([binary, profile, "sd", path], check=True)


if __name__ == "__main__":
    main(*sys.argv[1:])
