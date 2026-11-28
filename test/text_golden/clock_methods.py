"""Compile the clock row and header sampling paths with a deterministic RTC."""
from pathlib import Path
import sys

root, output = map(Path, sys.argv[1:])
sys.path.insert(0, str(root / "test/reader_lifecycle"))
from extract import definition

theme = (root / "src/components/themes/BaseTheme.cpp").read_text()
clock = (root / "src/activities/settings/ClockSettingsActivity.cpp").read_text()
parts = []
for signature in ("int BaseTheme::headerStatusInset(", "void BaseTheme::applyHeaderStatus(",
                  "freeink::ui::Rect BaseTheme::headerBand(", "static freeink::ui::Rect configureHeader(", "freeink::ui::Rect BaseTheme::prepareHeader("):
    parts.append(definition(theme, signature))
parts += [definition(theme, "void BaseTheme::drawHintLabel(").replace("BaseTheme::", ""),
          definition(theme, "void BaseTheme::drawButtonHints(").replace("BaseTheme::drawButtonHints", "drawBaseHints").replace(") const {", ") {")]
for method in ("drawHelpText", "drawSubHeader"):
    body = definition(theme, "void BaseTheme::" + method + "(")
    parts.append(body.replace("BaseTheme::", "").replace(") const {", ") {"))
output.write_text("\n\n".join(parts) + "\n")
output.with_name("sync_row.inc").write_text(definition(clock, "void ClockSettingsActivity::prepareRows(") + "\n")

# Preserve the production presentation type and methods; the host supplies its board theme and sensors.
components = root / "src/components"
header = (components / "SimpleScreenPresentation.h").read_text()
source = (components / "SimpleScreenPresentation.cpp").read_text()
methods = source[source.index("SimpleScreenPresentation::SimpleScreenPresentation("):source.index("#if FREEINK_DEVICE_X3\n#include <I18n.h>")]
output.with_name("presentation_methods.inc").write_text(definition(header, "class SimpleScreenPresentation {") + ";\n" + methods)
