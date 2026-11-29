"""Qualify the linked theme writer and queued-render continuations on the X3."""

from functools import cache
import json
from pathlib import Path
import re

from settings_rows import DELAY, NEW, DELETE, delay_paths


def qualify(im, ph, render_chain, input_prefixes, logger_bytes, limits):
    phys = {r["name"]: r for r in ph["functions"]}
    assert im.digest == ph["elf_sha256"]
    rom = json.loads((Path(__file__).parent / "data/rom.json").read_text())
    evidence = {}
    result = {}

    def link(*path):
        for a, b in zip(path, path[1:]):
            im.edge(a, b)
        return list(path)

    def report(key, task, paths, extra=0):
        path = max(paths, key=lambda p: sum(im.frame[n] for n in p))
        total = sum(im.frame[n] for n in path) + extra
        result[key] = dict(
            task=task, total=total, margin=limits[task] - total, chain=path, extra=extra
        )
        assert result[key]["margin"] >= 800, (key, result[key])

    render = "ActivityManager::renderTaskLoop()"
    root = ["vPortTaskWrapper", render]
    assert render_chain[:2] == root
    link(render, DELAY)
    body = im.blocks[render]
    (flag,) = im.lines(render, r"lbu\s+a5,.*<UITheme::instance\+0x126>$")
    branch = re.search(
        r"bnez\s+a5,([0-9a-f]+) <", body.split(flag, 1)[1].splitlines()[2]
    )
    assert branch, flag
    wait = body.split("\n" + branch[1] + ":", 1)[1].splitlines()
    assert re.search(r"li\s+a0,1$", wait[0]) and "<vTaskDelay>" in wait[2], wait[:3]
    resume = re.search(r"\sj\s+([0-9a-f]+) <", wait[3])
    assert resume and flag in body.split("\n" + resume[1] + ":", 1)[1].splitlines()[1]
    evidence["render admission"] = [
        flag,
        *body.split(flag, 1)[1].splitlines()[1:3],
        *wait[:4],
    ]
    ds = delay_paths(im)
    for fatal in [False, True]:
        report(
            "render/delay/" + ("assert" if fatal else "returning"),
            "render",
            [root + p for p in ds if (p[-1] == "__assert_func") == fatal],
            ph["C_fatal"] - im.frame["__assert_func"] if fatal else 0,
        )
    apply = im.one("SettingsActivity::applyUiSettingChange(")
    change = im.one("UITheme::changeTheme(")
    setter = im.one("UITheme::setTheme(")
    take = im.one("RenderLock::RenderLock(RenderLock::Mode)")
    give = "RenderLock::~RenderLock()"
    logger = "logPrintf(char const*, char const*, char const*, ...)"
    prefixes = [
        [*p[:-1], *link(apply, change)]
        for p in input_prefixes
        if apply in im.outgoing(p[-2])
    ]
    owners = {p[-3] for p in prefixes}
    assert len(owners) == 2 and owners == {
        n
        for n, b in im.blocks.items()
        if "<" + apply + ">" in b and apply in im.outgoing(n)
    }
    for n in owners:
        link(n, apply)
    assert im.outgoing(change) == {take, give, setter}
    evidence["blocking mode"] = im.lines(change, r"li\s+a1,0$") + im.lines(
        take, r"neg\s+a1,a1"
    )

    # Full frames, even across restored tail transfers.
    def paths(*suffix):
        link(change, *suffix)
        return [p + list(suffix) for p in prefixes]

    for n, child in [(take, "xQueueSemaphoreTake"), (give, "xQueueGenericSend")]:
        cap = phys[child]["shared_capsule"]
        assert cap and cap >= im.frame[child]
        report(
            "loop/" + child + "/qualified",
            "loop",
            paths(n, child),
            cap - im.frame[child],
        )
    report(
        "loop/take-assert",
        "loop",
        paths(take, "__assert_func"),
        ph["C_fatal"] - im.frame["__assert_func"],
    )
    roots = im.outgoing(setter)
    nothrow = "operator new(unsigned int, std::nothrow_t const&)"
    cover = "UITheme::supportsCoverGrid()"
    unique = {
        n for n in roots if n.startswith(("std::unique_ptr<", "std::__uniq_ptr_impl<"))
    }
    assert len(unique) == 3 and roots == {NEW, nothrow, logger, cover, *unique}
    for kind, cap in ph["roots"][NEW].items():
        report(
            "loop/setTheme/new/" + kind,
            "loop",
            paths(setter, NEW),
            cap["bytes"] - im.frame[NEW],
        )
    link(nothrow, "malloc")
    link(NEW, "malloc")
    report(
        "loop/setTheme/nothrow",
        "loop",
        paths(setter, nothrow),
        ph["roots"][NEW]["returning"]["bytes"] - im.frame[NEW],
    )
    themes = {"BaseTheme", "LyraTheme", "RoundedRaffTheme", "Lyra3CoversTheme"}
    assert set(re.findall(r"<vtable for (\w+)\+0x8>", im.blocks[setter])) == themes
    for u in sorted(unique):
        for table in sorted(themes if "BaseTheme" in u else {"LyraTheme"}):
            destructor = im.virtual(u, 4, table)
            assert destructor == table + "::~" + table + "()"
            link(destructor, DELETE)
            report(
                "loop/setTheme/dispose/" + u + "/" + table,
                "loop",
                [p + [u, destructor, DELETE] for p in paths(setter)],
                ph["roots"][DELETE]["returning"]["bytes"] - im.frame[DELETE],
            )
    formats = [
        im.bytes_at(int(a, 16), 64).split(b"\0")[0].decode()
        for a in re.findall(r"addi\s+a2,a2,-?\d+ # ([a-f0-9]+) <", im.blocks[setter])
    ]
    assert len(formats) == 5 and all(
        "%" not in t and ("theme" in t.lower()) for t in formats
    ), formats
    evidence["logger formats"] = formats
    report(
        "loop/setTheme/log",
        "loop",
        paths(setter, logger),
        logger_bytes - im.frame[logger],
    )

    # Compute full direct and tail closure of the ESP heap query and queue operations.
    # Unbound transfers must be resolved. memcpy/memset use the pinned ROM costs.
    # The info query supplies a non-null walker to tlsf_walk_pool.
    info = "multi_heap_get_info_impl"
    walk = "tlsf_walk_pool"
    callback = "multi_heap_get_info_tlsf"
    link(info, walk)
    im.indirect(walk, callback, "s1", im.initializer(info, callback))

    @cache
    def bound(n):
        if n == "__assert_func":
            return {"assert": (ph["C_fatal"], [n])}
        children = set()
        external = []
        for line in im.blocks[n].splitlines()[1:]:
            if not re.search(r"\s(?:j(?:alr?|r)?|b(?:eq|ne|ge|lt|gt|le)\w*)\s", line):
                continue
            m = re.search(r" <(.+)>$", line)
            if not m:
                assert n == walk and re.search(r"jalr\s+s1$", line), (n, line)
                children.add(callback)
                continue
            target = m[1]
            if target.startswith(n + "+0x"):
                continue
            if target not in im.frame:
                assert target in rom, (n, target)
                external.append((rom[target], target))
                continue
            im.edge(n, target)
            children.add(target)
        best = {"returning": (im.frame[n], [n])}
        for c in children:
            for k, (size, path) in bound(c).items():
                v = im.frame[n] + size
                if k not in best or v > best[k][0]:
                    best[k] = (v, [n, *path])
        for cost, target in external:
            if im.frame[n] + cost > best["returning"][0]:
                best["returning"] = (im.frame[n] + cost, [n])
        return best

    for suffix in [
        [setter, cover],
        [take, "xQueueSemaphoreTake"],
        [give, "xQueueGenericSend"],
    ]:
        pre = paths(*suffix)
        for kind, (size, chain) in bound(suffix[-1]).items():
            extended = [p + chain[1:] for p in pre]
            report(
                "loop/" + suffix[-1] + "/" + kind,
                "loop",
                extended,
                size - sum(im.frame[n] for n in chain),
            )
    assert len(result) == 24, result.keys()
    return {"routes": result, "evidence": evidence}
