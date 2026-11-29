"""Deliberately remove linked Settings row continuations from a qualified X3 audit."""

import argparse
from pathlib import Path
import re
from unittest.mock import patch

import screen_stack as stack
import settings_rows as rows


def check(folder):
    report = stack.read(folder / "simple-screen-stack.json")
    image = stack.Image(folder / "stack/candidate/default")
    assert image.digest == report["elf"]
    actual = report["routes"]
    rows.check_coverage(actual)
    required = [k for k in actual if k.startswith("settings-rows/") and k.endswith(
        ("/release", "/acquire", "/acquire-assert", "/fatal", "growth/returning")
    )]
    for key in sorted(required):
        try:
            rows.check_coverage(actual.keys() - {key})
        except AssertionError as error:
            assert key in str(error), (key, error)
        else:
            raise AssertionError(("accepted missing route", key))
        print("rejected missing route", key)

    guard = report["settings_row_guard"]["acquire"]
    assign, = [n for n in image.outgoing(rows.ROWS) if "::_M_fill_assign(" in n]
    fill, = [n for n in image.outgoing(assign) if "std::__do_uninit_fill_n<" in n]
    cases = [
        (rows.SCENE, rows.ROWS, "dirty rebuild"),
        (rows.ROWS, assign, "vector assign"),
        (assign, fill, "string fill"),
        (assign, rows.NEW, "string-vector growth"),
        (rows.NEW, "__cxa_throw", "allocator failure"),
        (rows.REBUILD, guard, "input guard"),
        (rows.SCENE, guard, "render guard"),
        (guard, rows.DELAY, "contention delay"),
        ("xTaskResumeAll", "vPortYield", "scheduler yield"),
    ]
    instructions = []
    if rows.ATOMIC_LOAD in image.outgoing(guard):
        cases.append((guard, rows.ATOMIC_LOAD, "outlined guard load"))
        load, = image.lines(rows.ATOMIC_LOAD, r"lbu\s+a0,0\(a0\)")
        instructions.append((rows.ATOMIC_LOAD, load, "atomic load leaf"))
    for caller, target, name in cases:
        site = image.lines(caller, r"\s(?:j|jalr?)\s+.*<" + re.escape(target) + ">$")[0]
        instructions.append((caller, site, name))
    reserve, grow = image.lines(rows.ROWS, r"\s(?:j|jalr?)\s+.*<" + re.escape(rows.NEW) + ">$")
    instructions.extend([(rows.ROWS, reserve, "descriptor reserve"), (rows.ROWS, grow, "descriptor growth")])
    for task, sites in report["settings_row_guard"]["release_sites"].items():
        store, = [s for s in sites if re.search(r"\bsb\s+zero,", s)]
        caller = actual["settings-rows/" + task + "/release"]["chain"][-1]
        instructions.append((caller, store.strip(), task + " guard release"))

    for caller, site, name in instructions:
        original = image.blocks[caller]
        assert original.count(site) == 1
        image.blocks[caller] = original.replace(site, "")
        image.outgoing.cache_clear()
        try:
            with patch.object(stack, "Image", return_value=image):
                stack.audit(folder, None, report["mode"])
        except AssertionError as error:
            assert caller in str(error), (name, error)
        else:
            raise AssertionError(("accepted missing instruction", name, site))
        finally:
            image.blocks[caller] = original
            image.proof.clear()
            image.restored.clear()
        print("rejected missing instruction", name, site)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", required=True, type=Path)
    if not __debug__:
        parser.error("run with assertions enabled")
    check(parser.parse_args().audit)
