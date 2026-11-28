"""Check the linked simple-screen band entry points and capture their callers' instructions."""
import argparse
import hashlib
from pathlib import Path
import re
import subprocess

p = argparse.ArgumentParser()
p.add_argument('--tool-prefix', required=True)
p.add_argument('release', type=Path)
p.add_argument('comparison', type=Path)
a = p.parse_args()
owners = ('BootActivity::paintSplash()', 'SimpleScreenPresentation::paintBuffered()', 'xp_ffi::app::scene::simple::try_paint')
capture = ('GfxRenderer::compareUiBands(', 'SimpleScreenPresentation::nextComparisonBand()', 'xp_native_simple_next_band',
           'SimpleScreenPresentation::beginComparison()', 'PreparedScreenText::beginPreparation()',
           'PreparedTextLines::emit(', 'PreparedUiLabel::draw(', 'PreparedScreenText::widgetMetric(',
           'GfxRenderer::glyphBaseline(', 'GfxRenderer::drawPositionedGlyphRun(',
           'BootActivity::paintSplash()', 'SimpleScreenPresentation::paintBuffered()', 'xp_native_simple_screen',
           'xp_native_simple_chrome', 'xp_native_simple_release', 'xp_ffi::app::scene::simple::try_paint')
release_owners = ('BootActivity::onEnter()', 'SettingsUiActivity::render(RenderLock&&)', 'xp_ffi::app::scene::paint')
required = {
    owners[0]: 'GfxRenderer::compareUiBands(',
    owners[1]: 'SimpleScreenPresentation::nextComparisonBand()',
    owners[2]: 'xp_native_simple_next_band',
    release_owners[0]: 'BootUiActivity::paintBootView(',
    release_owners[1]: 'RustActivityAdapter::render(',
    release_owners[2]: 'xp_ui::ffi::render',
}
for image, enabled in [(a.release,False),(a.comparison,True)]:
    symbols = subprocess.check_output([a.tool_prefix+'nm','-nSC',image],text=True)
    found = {}
    for line in symbols.splitlines():
        m = re.fullmatch(r'([0-9a-f]+) ([0-9a-f]+) [TtWw] (.+)',line)
        if m: found[m[3]] = (int(m[1],16),int(m[2],16))
    print(image, hashlib.sha256(image.read_bytes()).hexdigest(), 'comparison', enabled)
    for prefix in capture:
        names = [n for n in found if n.startswith(prefix)]
        if bool(names) != enabled:
            raise ValueError((image, prefix, names))
        print(prefix, len(names))
    section = 'SettingsActivity::render(RenderLock&&)'
    required[section] = 'SettingsUiActivity::render(RenderLock&&)'
    for name in (owners if enabled else release_owners) + (section,):
        start, size = found[name]
        body = subprocess.check_output([a.tool_prefix+'objdump','-dC','--start-address='+hex(start),'--stop-address='+hex(start+size),image],text=True)
        if required[name] not in body:
            raise ValueError(f"{name}: missing linked call to {required[name]}")
        print(body)
