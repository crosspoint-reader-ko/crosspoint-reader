"""Qualify the original buffered fallback in the inherited route table.

The separate simple-screen report follows successful captures and the native
Settings direct fallback. A declined Rust capture returns before this painter.
"""


def qualify(routes, functions, blocks, call):
    paint = "xp_ffi::app::scene::paint"
    simple = "xp_ffi::app::scene::simple::try_paint"
    original = "RustActivityAdapter::paintRustScene(XpUiScene const&, bool)"
    finish = "RustActivityAdapter::finishPaintedScene(XpUiScene const&, bool)"
    publish = "RustActivityAdapter::publishRustScene(XpUiScene const&)"
    render = "xp_ui::ffi::render"
    proof = {}
    for name, row in routes.items():
        chain = row["segments"]
        if finish in functions and publish in chain and chain[chain.index(publish) - 1] == original:
            proof[name] = [call(original, finish), call(finish, publish)]
            chain.insert(chain.index(publish), finish)
        if simple not in functions or paint not in chain:
            continue
        i = chain.index(paint)
        caller = chain[i - 1]
        targets = {c["name"] for c in functions.get(caller, {}).get("calls", [])}
        if simple not in targets:
            continue
        (fallback,) = targets.intersection((paint + "_current", paint))
        prefix = [fallback]
        if fallback != paint and "<" + render + ">" not in blocks[fallback]:
            prefix.append(paint)
        proof[caller] = [call(a, b) for a, b in zip([caller, *prefix], [*prefix, render])]
        assert chain[i + 1] == render
        chain[i : i + 1] = prefix
    return proof
