#pragma once

#include <GfxRenderer.h>
#include <Logging.h>

class SimpleScreenFonts {
  const XpLoadedFonts* owner;
  bool active;
  bool sealed = false;
  bool attempted = false;

 public:
  explicit SimpleScreenFonts(const GfxRenderer& renderer)
      : owner(renderer.getFontMap().raw()), active(xp_font_screen_begin(owner)) {}
  ~SimpleScreenFonts() {
    if (active && !xp_font_screen_end(owner)) LOG_ERR("FBF", "Screen glyph missing from resident font");
  }
  SimpleScreenFonts(const SimpleScreenFonts&) = delete;
  SimpleScreenFonts& operator=(const SimpleScreenFonts&) = delete;

  bool readyForBands() const { return sealed; }
  bool prepareBands() {
    if (active && !attempted) {
      attempted = true;
      sealed = xp_font_screen_seal(owner);
    }
    return sealed;
  }
};
