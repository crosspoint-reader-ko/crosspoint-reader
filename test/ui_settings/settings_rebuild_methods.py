"""Use the section's production row ownership with a deterministic settings catalog."""
import sys
from pathlib import Path

root, output = map(Path, sys.argv[1:])
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "reader_lifecycle"))
from extract import definition

section = (root / "src/activities/settings/SettingsActivity.cpp").read_text()
facade = (root / "src/activities/settings/SettingsUiActivity.cpp").read_text()
parts = [definition(section, "void SettingsActivity::rebuildSettings("),
         definition(section, "void SettingsActivity::render("),
         definition(section, "void SettingsActivity::rebuildRowItems("),
         definition(facade, "const char* SettingsUiActivity::text(")]
if "bool SettingsActivity::buildRustScene(" in section:
    parts.append(definition(section, "bool SettingsActivity::buildRustScene("))
output.write_text("\n\n".join(parts) + "\n")
