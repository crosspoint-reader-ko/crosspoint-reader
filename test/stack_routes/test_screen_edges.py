"""Drop one edge from real diagnostic disassembly and require qualification to fail."""

import argparse
import gc
from pathlib import Path
import re
from unittest.mock import patch

import screen_stack as stack


def check(audit, base):
    image = stack.Image(audit / "stack/candidate/default")
    chrome = image.one(stack.P + "paintChrome(")
    settings = stack.NATIVE
    stage = image.one(stack.P + "paintResource(")
    cases = [
        (stack.RESOURCE, r"\sjr\s+a5$", "forward source"),
        (stack.RESOURCE, r"<xp_native_simple_chrome>$", "chrome"),
        (chrome, r"lw\s+a6,16\(a5\)", "theme footer slot"),
        (stage, r"\s(?:jr|jalr)\s+a6$", "native source"),
        (settings, r"<" + re.escape(stack.PAINT) + ">$", "native fallback"),
        (stack.SIMPLE, r"<xp_native_simple_screen>$", "admission"),
        (stack.SIMPLE, r"<xp_native_simple_release>$", "release"),
        ("BootActivity::paintSplash()", r"<xp_font_screen_seal>$", "boot seal"),
        ("xp_ffi::textm::draw_pixels", r"\sjalr\s+s6$", "SD prewarm"),
    ]
    capture = next((n for n in image.outgoing(settings) if "::{lambda()#" in n), settings)
    cases.append((capture, r"<SimpleScreenPresentation::paintBuffered\(\)>$", "native success"))
    cases.append((chrome, r"<PreparedHeader::paint\(.+>$", "prepared header"))
    for caller, pattern, description in cases:
        original = image.blocks[caller]
        modified = "\n".join(line for line in original.splitlines() if not re.search(pattern, line))
        assert len(modified.splitlines()) < len(original.splitlines()), (description, pattern)
        image.blocks[caller] = modified
        image.outgoing.cache_clear()
        try:
            with patch.object(stack, "Image", return_value=image):
                stack.audit(audit, base, "compare")
        except AssertionError as error:
            assert caller in str(error), (description, error)
            print(f"rejected missing {description} edge in {caller}")
        else:
            raise AssertionError(f"accepted missing {description} edge in {caller}")
        finally:
            image.blocks[caller] = original
            image.proof.clear()
            image.restored.clear()
            gc.collect()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", required=True, type=Path)
    parser.add_argument("--base-audit", type=Path, help="regenerate the pinned comparison totals")
    options = parser.parse_args()
    check(options.audit, options.base_audit)
