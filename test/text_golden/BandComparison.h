#pragma once

#include <GfxRenderer.h>
#include <HalStorage.h>
#include <PreparedScreenText.h>
#include <xp_ui_settings.h>

#include <algorithm>
#include <cassert>

#include "../panel_reference/BandPaint.h"
#include "components/SimpleScreenFonts.h"

template <class PaintBand>
void comparePhysicalRows(GfxRenderer& renderer, HalDisplay& display, PaintBand paintBand) {
  const auto expected = display.pixels;
  display.pixels.fill(0x69);
  constexpr int bandRows = 17;
  constexpr int height = HalDisplay::DISPLAY_HEIGHT;
  constexpr int stride = HalDisplay::DISPLAY_WIDTH_BYTES;
  constexpr int count = (height + bandRows - 1) / bandRows;
  const auto initialStorageCalls = textGoldenStorageCalls;
  auto paint = [&](uint8_t* pixels, int row, int rows) {
    XpGlyphTarget target{pixels,
                         static_cast<uint32_t>(rows * stride),
                         HalDisplay::DISPLAY_WIDTH,
                         height,
                         stride,
                         row,
                         rows,
                         {0, 0, renderer.getScreenWidth(), renderer.getScreenHeight()},
                         static_cast<uint8_t>(renderer.getOrientation()),
                         0,
                         0,
                         1,
                         0};
    assert(paintBand(target));
  };
  checkBandPaint(expected, height, stride, 0xa5, paint);
  // Also visit the diagnostic's actual strips alternately from the two ends.
  for (int i = 0; i < count; ++i) {
    const int index = (i & 1) ? count - 1 - i / 2 : i / 2;
    const int row = index * bandRows;
    checkBandPaintRows(expected, height, stride, 0x5a, row, std::min(bandRows, height - row), 0xb6, paint);
  }
  assert(initialStorageCalls == textGoldenStorageCalls);
  assert(std::all_of(display.pixels.begin(), display.pixels.end(), [](uint8_t b) { return b == 0x69; }));
}

inline void compareSceneBands(GfxRenderer& renderer, HalDisplay& display, const XpUiScene& scene,
                              const XpUiPaint* paint = nullptr) {
  const bool originalPolarity = display.inverted;
  for (bool inverted : {false, true}) {
    display.inverted = inverted;
    SimpleScreenFonts fonts(renderer);
    assert(renderer.drawUiScene(scene, paint));
    assert(fonts.prepareBands());
    comparePhysicalRows(renderer, display,
                        [&](const XpGlyphTarget& target) { return renderer.drawUiScene(scene, target, paint); });
  }
  display.inverted = originalPolarity;
}

void compareChromeBands(GfxRenderer&, HalDisplay&, const XpUiScene&, const XpUiPaint&, uint32_t header, uint32_t footer,
                        const char* title, bool crash = false, int kind = -1,
                        const XpUiSettingsResources* rows = nullptr, const char* const* footerLabels = nullptr);
