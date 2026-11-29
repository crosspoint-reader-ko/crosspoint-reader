"""Check the ABI inventory against the compiled host observer and the pinned SDK."""
import re
import sys
from pathlib import Path


def audit(root, generated):
    crate = root / "rust/crates/xp-ffi"
    header = (crate / "include/xp_ffi.h").read_text()
    rust = (crate / "src/textm.rs").read_text()
    # The other native APIs handle bidi scratch or rasterize glyphs. Callback-face
    # APIs all measure. Include public prototypes even without current C++ callers.
    public = set(re.findall(r"^\w+[ *]+(xp_(?:native|textm)_\w+)\(", header, re.M))
    excluded = {"xp_native_draw", "xp_native_bidi_acquire", "xp_native_bidi_release", "xp_native_draw_pixels",
                "xp_native_draw_pixels_traced", "xp_native_draw_scaled_pixels"}
    for name in sorted(public - excluded):
        signature = rf'pub unsafe extern "C" fn {name}\([^{{]*\)\s*(?:-> \w+)?\s*\{{'
        if not re.search(signature + r'\s*#\[cfg\(feature = "app-test"\)\]\s*count_measurement\(\);', rust):
            raise ValueError(f"unobserved text measurement ABI: {name}")

    sdk = root / "freeink-sdk/libs/ui/FreeInkUI/include/FreeInkUICore.h"
    target = sdk.read_text().split("class DrawTarget {", 1)[1].split("\n};", 1)[0]
    operations = set(re.findall(r"virtual\s+\w+\s+(\w+)\(", target))
    metrics = {"measureText", "inkBounds", "lineHeight"}
    painting = {"clipRect", "setClipRect", "fill", "stroke", "line", "text", "triangle", "bitmap"}
    if operations != metrics | painting:
        raise ValueError("review new SDK DrawTarget operations for band measurement")

    # SDK wrapped measurement performs layout even when every primitive is cached.
    core = (generated / "freeink-ui/FreeInkUICore.h").read_text()
    layout = core.split("inline void layoutText(", 1)[1].split("if (", 1)[0]
    wrapped = core.split("inline Size measureWrappedText(", 1)[1].split("\n}", 1)[0]
    if '::screenHeap::measured("SDK layoutText");' not in layout or "layoutText(target," not in wrapped:
        raise ValueError("unobserved SDK layoutText or measureWrappedText")

    gfx = (root / "lib/GfxRenderer/GfxRenderer.h").read_text()
    public_text = gfx.split("  int getTextWidth(", 1)[1].split("  int getTextHeight(", 1)[0]
    methods = set(re.findall(r"^  [\w:<>]+ (\w+)\(", public_text, re.M)) | {"getTextWidth", "getTextHeight"}
    methods -= {"drawText", "drawCenteredText", "drawTextRotated90CW", "drawScaledCodepoint"}
    methods.update(("resolveTextFontId", "glyphBaseline"))
    for file, names in (("GfxRenderer", methods), ("EpdFont", {"getGlyphMetrics", "getKerning"})):
        observed = (generated / (file + ".cpp")).read_text()
        for name in sorted(names):
            if f'screenHeap::measured("{name}");' not in observed:
                raise ValueError(f"unobserved {file} measurement: {name}")


if __name__ == "__main__":
    audit(*map(Path, sys.argv[1:]))
