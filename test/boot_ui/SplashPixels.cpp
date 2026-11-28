#include <FontCacheManager.h>
#include <FontDecompressor.h>
#include <builtinFonts/all.h>
#include <fontIds.h>

#include "BandComparison.h"
#include "Trace.h"
#include "components/BootSplashPresentation.h"
#include "images/Logo120.h"

void textGoldenGlyph(const EpdFontFamily&, uint32_t, int, int, EpdFontFamily::Style) {}
void textGoldenScaled(int, uint32_t, int, int, EpdFontFamily::Style) {}

int main() {
  HalDisplay display;
  GfxRenderer renderer(display);
  renderer.begin();
  static EpdFont regular(&ubuntu_10_regular), bold(&ubuntu_10_bold);
  for (int id : {UI_10_FONT_ID, SMALL_FONT_ID}) renderer.insertFont(id, EpdFontFamily(&regular, &bold));
  FontDecompressor decompressor;
  assert(decompressor.init());
  FontCacheManager cache(renderer.getFontMap(), renderer.getSdCardFonts(), renderer.getTtfFonts());
  cache.setFontDecompressor(&decompressor);
  renderer.setFontCacheManager(&cache);
  for (int orientation = 0; orientation < 4; ++orientation) {
    renderer.setOrientation(static_cast<GfxRenderer::Orientation>(orientation));
    renderer.setClipRect(0, 0, renderer.getScreenWidth(), renderer.getScreenHeight());
    BootSplashPresentation splash(renderer, "1.2.3", "CrossPoint", "Booting…");
    XpUiScene scene{};
    assert(splash.prepare(scene));
    const auto resources = splash.resources();
    assert(renderer.drawUiScene(scene, &resources));
    const auto expected = display.pixels;
    assert(renderer.compareUiBands(scene, &resources));
    assert(display.pixels == expected);
    const int width = renderer.getScreenWidth(), height = renderer.getScreenHeight();
    renderer.clearScreen();
    renderer.drawImage(Logo120, (width - 120) / 2, (height - 120) / 2, 120, 120);
    renderer.drawCenteredText(UI_10_FONT_ID, height / 2 + 70, "CrossPoint", true, EpdFontFamily::BOLD);
    renderer.drawCenteredText(SMALL_FONT_ID, height / 2 + 95, "Booting…");
    renderer.drawCenteredText(SMALL_FONT_ID, height - 30, "1.2.3");
    assert(display.pixels == expected);
    compareSceneBands(renderer, display, scene, &resources);
  }
}
