#pragma once

#include <xp_page_paint.h>

#include "BandPaint.h"

// Fixtures publish this target through their existing xp_native_render_target callback.
template <class Side, class Raster, class Paint>
void checkPageTargetBands(Side& side, const Raster& reference, const XpGlyphTarget*& overrideTarget, Paint paint) {
  side.display.pixels.fill(0x5a);
  checkBandPaint(
      reference, HalDisplay::DISPLAY_HEIGHT, HalDisplay::DISPLAY_WIDTH_BYTES, 0x69,
      [&](uint8_t* pixels, int row, int rows) {
        XpPageTarget page{};
        side.renderer.pageTarget(page, false);
        page.glyphs.buffer = pixels;
        page.glyphs.bufferLen = rows * HalDisplay::DISPLAY_WIDTH_BYTES;
        page.glyphs.originY = row;
        page.glyphs.rows = rows;
        page.glyphs.strip = 1;
        overrideTarget = &page.glyphs;
        paint();
        overrideTarget = nullptr;
        if (!std::all_of(side.display.pixels.begin(), side.display.pixels.end(), [](uint8_t b) { return b == 0x5a; }))
          std::abort();
      });
  side.display.pixels = reference;
}
