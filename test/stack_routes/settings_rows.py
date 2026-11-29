"""Linked bounds for the two callers of the Settings section row guard."""

import re

SECTION = "SettingsActivity"
SCENE = SECTION + "::buildRustScene(XpUiScene&)"
REBUILD = SECTION + "::rebuildSettings()"
ROWS = SECTION + "::rebuildRowItems()"
NEW = "operator new(unsigned int)"
DELETE = "operator delete(void*, unsigned int)"
DELAY = "vTaskDelay"
LOOP = "SettingsUiActivity::loop()"
TOGGLE = SECTION + "::toggleSelectedSetting()"


def rebuild_bounds(im, physical, linked, prefix, record):
    linked(SCENE, ROWS)
    assign_targets = [n for n in im.outgoing(ROWS) if "::_M_fill_assign(" in n]
    assert len(assign_targets) == 1, (ROWS, "string vector assign", assign_targets)
    assign, = assign_targets
    # reserve and push_back growth are both inlined into rebuildRowItems.
    linked(ROWS, NEW)
    assert len(im.proof[ROWS, NEW]) == 2, (ROWS, "descriptor reserve and growth", im.proof[ROWS, NEW])
    linked(ROWS, assign, NEW)
    fill_targets = [n for n in im.outgoing(assign) if "std::__do_uninit_fill_n<" in n]
    assert len(fill_targets) == 1, (assign, "string fill", fill_targets)
    fill, = fill_targets
    linked(assign, fill)
    assert len(im.proof[assign, fill]) == 2, (assign, "fill new storage or extend within capacity")
    copy, = [n for n in im.outgoing(assign) if "::_M_assign(" in n]
    create, = [n for n in im.outgoing(fill) if "::_M_create(" in n]
    dispose, = [n for n in im.outgoing(copy) if "::_M_dispose(" in n]
    destroy, = [n for n in im.outgoing(assign) if n.endswith("::~vector()")]
    paths = {
        "descriptor-reserve-growth": [ROWS, NEW],
        "descriptor-release": [ROWS, DELETE],
        "string-vector-growth": [ROWS, assign, NEW],
        "string-copy-growth": [ROWS, assign, copy, create, NEW],
        "string-fill-growth": [ROWS, assign, fill, create, NEW],
        "string-copy-release": [ROWS, assign, copy, dispose, DELETE],
        "string-vector-release": [ROWS, assign, destroy, dispose, DELETE],
    }
    length_error = "std::__throw_length_error(char const*)"
    bad_alloc = "std::__throw_bad_alloc()"
    for caller, errors in ((ROWS, [length_error]), (assign, [length_error]), (create, [length_error, bad_alloc])):
        for error in errors:
            linked(caller, error)
    for key in ("descriptor-reserve-growth", "string-vector-growth", "string-fill-growth", "string-copy-growth"):
        path = paths[key][:-1]
        for error in (length_error, bad_alloc):
            if error in im.outgoing(path[-1]):
                linked(*path, error)
                record("settings-rows/rebuild/" + key + "/" + error, "render", prefix + path + [error],
                       extra=physical["C_fatal"] - im.frame[error])
    for label, path in paths.items():
        linked(*path)
        root = path[-1]
        for kind, capsule in physical["roots"][root].items():
            # The qualified physical capsule includes its own root frame.
            extra = capsule["bytes"] - im.frame[root]
            if kind == "fatal" and root == NEW:
                assert capsule["chain"] == [NEW, "__cxa_throw"], capsule
                linked(*capsule["chain"])
                assert capsule["bytes"] == im.frame[NEW] + physical["C_fatal"]
            if extra >= 0:
                record("settings-rows/rebuild/" + label + "/" + kind, "render", prefix + path, extra=extra)


def input_prefixes(im, routes, linked):
    def prefixes_to(symbol):
        prefixes = set()
        for r in routes.values():
            if r["task"] == "loop":
                chain = [f["name"] for f in r["frames"]]
                if symbol in chain:
                    prefixes.add(tuple(chain[:chain.index(symbol) + 1]))
        assert prefixes, symbol
        return [list(p) for p in sorted(prefixes)]

    def virtual(caller, offset, expected):
        assert im.virtual(caller, offset, SECTION) == expected, (caller, offset, expected)
        return expected

    prefix, = prefixes_to(LOOP)
    virtual(prefix[-2], 24, LOOP)
    adapter = "RustActivityAdapter::loop()"
    apply = "SettingsUiActivity::applyRustEffect(XpUiEffect const&)"
    activate = SECTION + "::activateIndex(int)"
    linked(LOOP, adapter)
    virtual(adapter, 108, apply)
    virtual(apply, 128, activate)
    toggle = prefix + [adapter, apply, *linked(activate, TOGGLE)]
    paths = [toggle + [im.edge(TOGGLE, REBUILD)]]

    enter = im.one("ActivityManager::begin(XpAppRuntime const&)::{lambda(void*)#2}::_FUN")
    entered = virtual(enter, 12, SECTION + "::onEnter()")
    paths.extend(p + linked(entered, REBUILD) for p in prefixes_to(enter))

    custom = virtual(LOOP, 164, SECTION + "::handleCustomInput()")
    popup = im.one("OptionPopup::handleInput(")
    invoke = "std::function<void (int)>::operator()(int) const"
    popup_prefix = prefix + linked(custom, popup, invoke)
    deliver = im.one("ActivityManager::begin(XpAppRuntime const&)::{lambda(void*, void const*)#1}::_FUN")
    # These children (text, language, and font settings) return a native
    # ActivityResult. Join the audited native with_result and delivery edges
    # at the shared pop closure, while with_result still holds the child result.
    native_delivery = [p for p in prefixes_to(deliver) if ">::pop::<" in p[-2]]
    pop, = {p[-2] for p in native_delivery}
    delivery = [p + [deliver] for p in prefixes_to(pop) if "::with_result::receive" in p[-2]]
    assert delivery, pop
    handlers = sorted(n for n in im.frame if TOGGLE + "::{lambda" in n and "::_M_invoke(" in n
                      and REBUILD in im.outgoing(n))
    assert sum("void (int)" in n for n in handlers) == 3 and len(handlers) == 6, handlers
    for handler in handlers:
        binding = im.initializer(TOGGLE, handler)
        parents = [popup_prefix] if "void (int)" in handler else delivery
        for parent in parents:
            im.indirect(parent[-1], handler, "a5" if parent[-1] == invoke else "s0", binding)
            paths.append(parent + linked(handler, REBUILD))
    expected = {entered, TOGGLE, *handlers}
    parents = {n for n, block in im.blocks.items() if "<" + REBUILD + ">" in block and REBUILD in im.outgoing(n)}
    assert parents == expected, ("row rebuild callers", parents.symmetric_difference(expected))
    return paths


# All direct calls and tail transfers reachable from a one-tick task delay.
# Charge the assertion capsule separately, even on invalid kernel state.
SCHEDULER = {
    DELAY: "vTaskSuspendAll prvAddCurrentTaskToDelayedList xTaskResumeAll vPortYield __assert_func",
    "prvAddCurrentTaskToDelayedList": "uxListRemove vListInsert",
    "xTaskResumeAll": "__assert_func prvResetNextTaskUnblockTime vPortEnterCritical vPortExitCritical vPortYield xTaskIncrementTick",
    "xTaskIncrementTick": "__assert_func prvResetNextTaskUnblockTime",
    "vPortYield": "esp_crosscore_int_send_yield vPortYieldFromISR",
    "esp_crosscore_int_send_yield": "esp_crosscore_int_send",
    "esp_crosscore_int_send": "__assert_func vPortEnterCritical vPortExitCritical",
    "vPortEnterCritical": "xPortSetInterruptMaskFromISR",
    "vPortExitCritical": "__assert_func vPortClearInterruptMaskFromISR",
}


def delay_paths(im, root=DELAY):
    if root == "__assert_func":
        return [[root]]
    expected = set(SCHEDULER.get(root, "").split())
    targets = set()
    for line in im.blocks[root].splitlines()[1:]:
        if re.search(r"\s(?:j(?:alr?|r)?|b(?:eq|ne|ge|lt|gt|le)\w*)\s", line):
            site = re.search(r" <(.+)>$", line)
            assert site, (root, "unbound scheduler transfer", line)
            target = site[1]
            if not target.startswith(root + "+0x"):
                targets.add(target)
    assert targets == expected, (root, expected, targets)
    for child in sorted(expected):
        im.edge(root, child)
    return [[root, *tail] for c in sorted(expected) for tail in delay_paths(im, c)] or [[root]]


def guard_bounds(im, physical, linked, record, peak, prefixes, guard):
    delays = delay_paths(im)
    for task, paths in prefixes.items():
        caller, = {p[-1] for p in paths}
        linked(caller, guard, DELAY)
        entries = [p + [guard] for p in paths]
        for name, tails in (("acquire", [p for p in delays if p[-1] != "__assert_func"]),
                            ("acquire-assert", [p for p in delays if p[-1] == "__assert_func"])):
            extra = physical["C_fatal"] - im.frame["__assert_func"] if name == "acquire-assert" else 0
            chain = max((p + tail for p in entries for tail in tails), key=lambda c: peak(c, extra, False))
            record("settings-rows/" + task + "/" + name, task, chain, extra=extra)


def check_coverage(routes):
    required = {f"settings-rows/{task}/{op}" for task in ("loop", "render")
                for op in ("acquire", "acquire-assert", "release")}
    for op in ("descriptor-reserve-growth", "string-vector-growth", "string-fill-growth", "string-copy-growth"):
        required.update(f"settings-rows/rebuild/{op}/{kind}" for kind in ("returning", "fatal"))
    missing = required.difference(routes)
    assert not missing, ("missing settings row continuation", sorted(missing))


ATOMIC_LOAD = "std::atomic<bool>::load(std::memory_order) const"


def qualify(im, physical, routes, linked, render_prefix, record, peak):
    guard = im.one("SettingsRowsLock::SettingsRowsLock(SettingsRowsLock::State&")
    if ATOMIC_LOAD in im.outgoing(guard):
        assert im.outgoing(guard) == {DELAY, ATOMIC_LOAD}, (guard, im.outgoing(guard))
        im.edge(guard, ATOMIC_LOAD)
        # The outlined load is a zero-frame leaf, dominated by the existing delay continuation.
        words = re.findall(r"^\s*[0-9a-f]+:\s+([0-9a-f]+)\s", im.blocks[ATOMIC_LOAD], re.M)
        assert im.frame[ATOMIC_LOAD] == 0 and words == [
            "0330000f", "00054503", "0330000f", "00a03533", "8082"
        ], (ATOMIC_LOAD, words)
    else:
        assert im.outgoing(guard) == {DELAY}, (guard, im.outgoing(guard))
        im.lines(guard, r"lbu\s+a5,0\(s0\)")
    guard_fields = [*im.lines(guard, r"sb\s+a2,4\(a0\)"), *im.lines(guard, r"sw\s+a1,0\(a0\)")]
    prefixes = {"loop": input_prefixes(im, routes, linked), "render": [render_prefix]}
    guard_bounds(im, physical, linked, record, peak, prefixes, guard)
    rebuild_bounds(im, physical, linked, render_prefix, record)
    releases = {}
    acquire_sites = {}
    for task, paths in prefixes.items():
        caller, = {p[-1] for p in paths}
        # The constructor receives the stack address of the guard. Its first
        # word holds state and byte four holds the owner. Both destructors
        # inline the indexed, fenced store; there is no release callee.
        site, = im.proof[caller, guard]
        prologue = im.blocks[caller].split(site, 1)[0].splitlines()[-5:]
        offsets = [m[1] for line in prologue if (m := re.search(r"addi\s+a0,sp,(\d+)$", line))]
        assert len(offsets) == 1, (caller, "guard address", prologue)
        owner = 0 if task == "loop" else 1
        assert any(re.search(rf"li\s+a2,{owner}$", line) for line in prologue), (caller, "guard owner", prologue)
        acquire_sites[task] = [*prologue, site]
        offset = int(offsets[0])
        ops = [rf"lbu\s+a4,{offset + 4}\(sp\)", rf"lw\s+a5,{offset}\(sp\)", r"fence\s+rw,rw",
               r"add\s+a5,a5,a4", r"sb\s+zero,0\(a5\)", r"fence\s+rw,rw"]
        pattern = "\n".join(r"[^\n]+\b" + op for op in ops)
        stores = re.findall(pattern, im.blocks[caller])
        assert len(stores) == 1, (caller, "guard release", stores)
        releases[task] = stores[0].splitlines()
        chain = max(paths, key=lambda c: peak(c, 0, False))
        record("settings-rows/" + task + "/release", task, chain)
    return dict(acquire=guard, guard_fields=guard_fields, acquire_sites=acquire_sites, release_sites=releases,
                input_prefixes=sorted(set(tuple(p) for p in prefixes["loop"])))
