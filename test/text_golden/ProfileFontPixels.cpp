#include <FontCacheManager.h>
#include <FontDecompressor.h>
#include <GfxRenderer.h>
#include <PreparedScreenText.h>
#include <SdCardFont.h>
#include <TtfEpdFont.h>
#include <builtinFonts/all.h>
#include <fontIds.h>

#include <cassert>
#include <cstdio>
#include <fstream>
#include <iterator>
#include <vector>

#include "ScreenHeap.h"
#include "TextProfile.h"
#include "components/SimpleScreenFonts.h"

namespace {
const char* selected;
const char* fontPath;
const char* mode;
bool matched;

void check(TextProfile profile) {
  if (strcmp(profile.name, selected)) return;
  matched = true;
  HalDisplay panel;
  panel.profileWidth = profile.width;
  panel.profileHeight = profile.height;
  GfxRenderer renderer(panel);
  renderer.begin();
  auto ascii = ubuntu_10_regular;
  ascii.intervalCount = 1;
  EpdFont primary(&ascii);
  renderer.insertFont(UI_10_FONT_ID, EpdFontFamily(&primary));
  FontDecompressor decompressor;
  assert(decompressor.init());
  FontCacheManager cache(renderer.getFontMap(), renderer.getSdCardFonts(), renderer.getTtfFonts());
  cache.setFontDecompressor(&decompressor);
  renderer.setFontCacheManager(&cache);
  const bool vector = strcmp(mode, "sd") != 0;
  constexpr int fallback = 154;
  SdCardFont sd;
  std::vector<uint8_t> bytes;
  TtfEpdFont ttf;
  if (vector) {
    std::ifstream file(fontPath, std::ios::binary);
    bytes.assign(std::istreambuf_iterator<char>(file), {});
    assert(!bytes.empty());
    ttf.addResidentSource(0, bytes.data(), bytes.size());
    assert(ttf.load(12, false, 16384, 384));
    renderer.insertFont(fallback, ttf.family());
    renderer.registerTtfFont(fallback, &ttf);
  } else {
    assert(sd.load(fontPath));
    renderer.insertFont(fallback,
                        EpdFontFamily(sd.getEpdFont(0), sd.getEpdFont(1), sd.getEpdFont(2), sd.getEpdFont(3)));
    renderer.registerSdCardFont(fallback, &sd);
  }
  renderer.setFallbackFont(UI_10_FONT_ID, fallback);
  const char* label = vector ? "A long subtitle — Название книги" : "English עברית אבגדהוז";
  assert(renderer.resolveTextFontId(UI_10_FONT_ID, label, EpdFontFamily::REGULAR) == fallback);
  // Keep the ellipsis in the primary face along with the ASCII prefix.
  EpdUnicodeInterval intervals[2] = {ascii.intervals[0], {}};
  for (size_t i = 0; i < ubuntu_10_regular.intervalCount; ++i) {
    const auto range = ubuntu_10_regular.intervals[i];
    if (range.first <= 0x2026 && range.last >= 0x2026) {
      intervals[1] = {0x2026, 0x2026, static_cast<uint32_t>(range.offset + 0x2026 - range.first)};
      break;
    }
  }
  assert(intervals[1].first == 0x2026);
  ascii.intervals = intervals;
  ascii.intervalCount = 2;
  const bool clipped = strstr(mode, "clipped") != nullptr;
  if (clipped) {
    const auto visible = renderer.truncatedText(UI_10_FONT_ID, label, 37);
    assert(!visible.empty() &&
           renderer.resolveTextFontId(UI_10_FONT_ID, visible.c_str(), EpdFontFamily::REGULAR) == UI_10_FONT_ID);
  }
  for (int orientation = 0; orientation < 4; ++orientation) {
    renderer.setOrientation(static_cast<GfxRenderer::Orientation>(orientation));
    renderer.setClipRect(0, 0, renderer.getScreenWidth(), renderer.getScreenHeight());
    for (bool inverted : {false, true}) {
      panel.inverted = inverted;
      panel.pixels.fill(0x99);
      const auto paint = [&] {
        XpUiCommand command{};
        command.rect = {12, 31, 95, 62};
        command.font = UI_10_FONT_ID;
        command.max_lines = clipped ? 1 : 2;
        if (clipped) command.rect.w = 37;
        const XpUiRect clip{0, 0, static_cast<int16_t>(renderer.getScreenWidth()),
                            static_cast<int16_t>(renderer.getScreenHeight())};
        renderer.drawUiText(command, clip, label);
        if (!clipped) renderer.drawText(UI_10_FONT_ID, 16, 112, label);
      };
      if (vector) screenHeap::beginSequence();
      if (!strncmp(mode, "base", 4)) {
        paint();
      } else {
        SimpleScreenFonts fonts(renderer);
        PreparedScreenText runs(renderer);
        paint();
        const auto gold = panel.pixels;
        if (vector) {
          assert(!fonts.prepareBands() && !runs.beginBand());
          assert(panel.pixels == gold);
        } else {
          assert(fonts.prepareBands());
          runs.beginPreparation();
          paint();
          assert(runs.finishPass());
          for (int pass = 0; pass < 2; ++pass) {
            panel.pixels.fill(0x99);
            assert(runs.beginBand());
            paint();
            assert(runs.finishPass() && panel.pixels == gold);
          }
        }
      }
      if (vector) {
        screenHeap::printSequence();
        std::fflush(stdout);
        assert(std::fwrite(panel.pixels.data(), 1, panel.getBufferSize(), stdout) == panel.getBufferSize());
      }
    }
  }
}
}  // namespace

int profileFontPixels(const char* profile, const char* backend, const char* path) {
  selected = profile;
  fontPath = path;
  mode = backend;
  visitTextProfiles(check);
  return matched ? 0 : 2;
}
