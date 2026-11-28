#pragma once

#include <GfxRenderer.h>
#include <HalStorage.h>
#include <xp_ui_settings.h>

#include <algorithm>
#include <array>
#include <cassert>

#include "components/SimpleScreenFonts.h"

template <class PaintBand>
void comparePhysicalRows(GfxRenderer& renderer, HalDisplay& display, PaintBand paintBand) {
  const auto expected = display.pixels;
  display.pixels.fill(0x69);
  constexpr int bandRows = 17;
  constexpr int height = HalDisplay::DISPLAY_HEIGHT;
  constexpr int stride = HalDisplay::DISPLAY_WIDTH_BYTES;
  constexpr int count = (height + bandRows - 1) / bandRows;
  std::array<uint8_t, bandRows * stride + 2> band{};
  const auto initialStorageCalls = textGoldenStorageCalls;
  for (int pass = 0; pass < 3; ++pass) {
    for (int i = 0; i < count; ++i) {
      int index = i;
      if (pass == 1) index = count - 1 - i;
      if (pass == 2) index = (i & 1) ? count - 1 - i / 2 : i / 2;
      const int row = index * bandRows;
      const int rows = std::min(bandRows, height - row);
      const int bytes = rows * stride;
      const uint8_t sentinel = pass == 0 ? 0xa5 : 0x5a;
      band.fill(sentinel);
      XpGlyphTarget target{band.data() + 1,
                           static_cast<uint32_t>(bytes),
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
      assert(band.front() == sentinel);
      assert(std::all_of(band.begin() + 1 + bytes, band.end(), [=](uint8_t b) { return b == sentinel; }));
      assert(std::equal(band.begin() + 1, band.begin() + 1 + bytes, expected.begin() + row * stride));
    }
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
                        const XpUiSettingsResources* rows = nullptr);
