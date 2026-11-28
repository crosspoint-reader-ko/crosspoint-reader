"""Check both physical paint paths before charging the larger stack prefix."""
def qualify(routes, functions, blocks, call):
    simple = "xp_ffi::app::scene::simple::try_paint"
    if "xp_native_simple_screen" not in functions:
        return {}
    assert simple in functions
    paint = "xp_ffi::app::scene::paint"
    current = paint + "_current"
    render = "xp_ui::ffi::render"
    publish = "RustActivityAdapter::publishRustScene(XpUiScene const&)"
    finish = "RustActivityAdapter::finishPaintedScene(XpUiScene const&, bool)"
    original = "RustActivityAdapter::paintRustScene(XpUiScene const&, bool)"
    proof = {}
    def targets(name):
        return {c["name"] for c in functions[name]["calls"]}
    def through(first):
        if render in targets(first):
            return [first]
        helper, = {n for n in targets(first) if n in functions and
                   n.startswith("xp_ffi::app::scene::") and render in targets(n)}
        return [first, helper]
    converted = through(simple)
    dispatch = "xp_ffi::app::scene::simple::resource"
    assert functions[dispatch]["frame"] == 0 and "jr\ta" in blocks[dispatch]
    proof["dispatch"] = blocks[dispatch]
    assert not targets(simple).intersection((paint, current))
    parents = {}
    for name, row in routes.items():
        chain = row["segments"]
        if publish in chain and chain[chain.index(publish) - 1] == original:
            proof[name] = [call(original, finish), call(finish, publish)]
            chain.insert(chain.index(publish), finish)
        if paint not in chain:
            continue
        i = chain.index(paint)
        caller = chain[i - 1]
        if caller not in functions or simple not in targets(caller):
            continue
        assert chain[i + 1] == render
        fallback, = targets(caller).intersection((current, paint))
        buffered = through(fallback)
        paths = [converted, buffered]
        # Separate calls from the owner: try_paint has returned when the
        # original buffered painter starts on a declined capture.
        proof[caller] = [[call(a, b) for a, b in zip([caller, *seq], [*seq, render])] for seq in paths]
        totals = [sum(functions[step]["frame"] for step in seq) for seq in paths]
        parents[caller] = totals
        chain[i:i + 1] = paths[totals.index(max(totals))]
    assert len(parents) == 5, sorted(parents)
    proof["prefix_bytes_converted_buffered"] = parents
    return proof
