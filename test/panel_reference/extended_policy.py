"""Acceptance rules for the extended FBF-2 capture and its standalone replay."""
from contextlib import redirect_stdout
from io import StringIO
from itertools import zip_longest

WORKLOADS = frozenset((
    "kr", "en", "small", "bench", "kern", "capacity", "uc8279d", "x4",
    "uc8253", "korean", "rapid", "menu", "toolbar", "image", "builtin",
))

# The unmatched image restore on 6bcaa3683 changed only the battery label.
# These fingerprints bind the entire decoded image and each complete SPI plane.
RESTORE_SCREENS = (
    "035428b4e283048936e7b21efe1125fdbf4b447e5cf83b4e8764381713c927f8",
    "c4a9b9da73e7282559cb31c23a015ca6c44de383285140cb6f00e584dd632878",
)
RESTORE_PLANES = (
    "- 52272 e692dc7b392ce2a58ad5e4cdff0bdfcbae73b6396ea33f53f5efaf45076b1c73",
    "- 52272 ebd06deccd7ff3070a04477717acfe70d252affcf898559e55d7e4d1b0a83fc4",
)
RESTORE_CHANGES = [(index, *RESTORE_PLANES) for index in (1155, 1158, 1238, 1241)]


def roles(case):
    if case not in WORKLOADS:
        raise ValueError(f"Unknown workload {case}")
    pairs = {"original": ("base", "final")}
    if case == "builtin":
        pairs["matched"] = ("matched-base", "final")
    if case == "image":
        pairs["matched"] = ("timed-base", "timed-final")
    return pairs


def verify_pair(case, label, reference, paths, base, final, delta):
    if label not in roles(case):
        raise ValueError((case, label, "unknown scenario"))
    command = 0x20 if case == "x4" else 0x12
    try:
        with redirect_stdout(StringIO()):
            reference.compare(*paths, command)
    except ValueError as error:
        if (case, label) != ("image", "original") or not str(error).startswith("first difference at record"):
            raise
        first, second = (reference.wire(path, command)[0] for path in paths)
        changes = [(i, a, b) for i, (a, b) in enumerate(zip_longest(first, second)) if a != b]
        if changes != RESTORE_CHANGES:
            raise ValueError((case, label, "unexpected wire change", changes[:8])) from error
        before, after = base["pixels"], final["pixels"]
        if (before.keys() != after.keys()
                or {k for k in before if before[k] != after[k]} != {"restored"}
                or (before["restored"], after["restored"]) != RESTORE_SCREENS):
            raise ValueError((case, label, "unexpected restored pixels")) from error
        if delta != ["pixels"]:
            raise ValueError((case, label, delta)) from error
        return str(error)
    if delta:
        raise ValueError((case, label, delta))
    return None
