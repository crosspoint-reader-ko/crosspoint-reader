#include "ChromeFixture.h"

#include <BoardConfig.h>
#include <FreeInkUIIcon.h>
#include <Memory.h>
#include <xp_hal.h>

#include <cassert>
#include <cstdio>

#include "BandComparison.h"
#include "components/HeaderBackTapTarget.h"
#include "components/UIScale.h"
#include "components/icons/headerIcons.h"

namespace fui = freeink::ui;
#include "HeaderFixtureHardware.h"
#include "clock_methods.inc"

void paintRemapHint(GfxRenderer& renderer, const XpUiCommand& c) {
  const Rect rect{c.rect.x, c.rect.y, c.rect.w, c.rect.h};
  if (c.resource == 0x80000004u) {
    drawSubHeader(renderer, rect, "Press a front button", nullptr);
  } else {
    drawHelpText(renderer, rect, c.resource == 0x80000005u ? "Already assigned" : "Hold to reset");
  }
}

namespace presentation_fixture {
struct MappedInputManager {
  struct Labels {
    const char *btn1, *btn2, *btn3, *btn4;
  };
};
struct BaseTheme {
  int homeThemeKind() const { return 0; }
  void drawButtonHints(GfxRenderer& r, const char* a, const char* b, const char* c, const char* d) const {
    drawBaseHints(r, a, b, c, d);
  }
};
const BaseTheme theme;
static const std::function<void(GfxRenderer&)>* previewPaint;
struct PreparedStatusPreview {
  void paint(GfxRenderer& r) { (*previewPaint)(r); }
};
#define GUI theme
#include "presentation_methods.inc"
#undef GUI
}  // namespace presentation_fixture

void compareChromeBands(GfxRenderer& renderer, HalDisplay& display, const XpUiScene& scene, const XpUiPaint& body,
                        uint32_t header, uint32_t footer, const char* title, bool crash) {
  using namespace presentation_fixture;
  const auto original = display.pixels;
  const bool polarity = display.inverted;
  for (bool inverted : {false, true}) {
    display.inverted = inverted;
    withPreviewFixture([&](const std::function<void(GfxRenderer&)>& preview) {
      previewPaint = &preview;
      const bool keyboard = header == 1;
      const MappedInputManager::Labels hints{"Back", crash ? "" : "Select",
                                             crash      ? ""
                                             : keyboard ? "Left"
                                                        : "Up",
                                             crash      ? ""
                                             : keyboard ? "Right"
                                                        : "Down"};
      SimpleScreenPresentation frame(
          renderer, scene, body, header, footer,
          {&hints, [](const void* owner) { return *static_cast<const MappedInputManager::Labels*>(owner); }});
      if (crash) frame.useSceneChromeClip();
      if (footer == 1001) frame.setPortraitFooterClip();
      halClock.reset();
      assert(frame.prepareHeader(title, nullptr, !crash));
      assert(!frame.prepareBands());
      assert(frame.paintBuffered());
      XpGlyphTarget empty{};
      assert(!frame.paintBand(empty));
      assert(frame.prepareBands());
      const auto clocks = halClock.samples, batteries = powerManager.samples, charges = gpio.samples;
      comparePhysicalRows(renderer, display, [&](const XpGlyphTarget& target) { return frame.paintBand(target); });
      assert(clocks == halClock.samples && batteries == powerManager.samples && charges == gpio.samples);
      previewPaint = nullptr;
    });
  }
  display.pixels = original;
  display.inverted = polarity;
}
