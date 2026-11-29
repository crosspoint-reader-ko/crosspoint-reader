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
#include "SplashOwnerFixture.h"
#include "TextProfile.h"
#include "components/BootSplashPresentation.cpp"
#include "components/SimpleScreenFonts.h"

namespace {
const char* selected;
const char* fontPath;
const char* mode;
bool matched;

void writeCapture(const TextProfile& profile, int orientation, bool inverted, const HalDisplay& panel,
                  const uint8_t* frame, unsigned refusals, unsigned publishes) {
  screenHeap::printSequence();
  const auto bytes = panel.getBufferSize();
  std::printf("FRAME %s %s %d %d %u %u %u %u\n", profile.name, mode, orientation, inverted, bytes, refusals, publishes,
              panel.refreshes);
  assert(std::fwrite(frame, 1, bytes, stdout) == bytes);
}

void checkSplash(const TextProfile& profile, int orientation, bool inverted, HalDisplay& panel, GfxRenderer& renderer,
                 const char* label) {
  decltype(panel.pixels) displayed{};
  panel.capturedAtRefresh = displayed.data();
  splashTitle = label;
  splashFontRefusals = 0;
  unsigned publishes = 0;
  screenHeap::beginSequence();
  if (!strcmp(mode, "owner-decline")) {
    BootActivity owner{{}, renderer, panel};
    owner.onEnter();
    assert(owner.publication.ready && !owner.gate.failed && !owner.rejections);
    publishes = owner.publishes;
  } else {
    BootSplashPresentation splash(renderer, "1.2.3", label, "Booting…");
    XpUiScene scene{};
    const auto resources = splash.resources();
    assert(splash.prepare(scene) && renderer.drawUiScene(scene, &resources));
    renderer.displayBuffer(HalDisplay::FAST_REFRESH);
  }
  writeCapture(profile, orientation, inverted, panel, displayed.data(), splashFontRefusals, publishes);
  panel.capturedAtRefresh = nullptr;
}

void checkPair(TextProfile profile, int orientation, bool inverted) {
  HalDisplay panel;
  panel.profileWidth = profile.width;
  panel.profileHeight = profile.height;
  assert(panel.getBufferSize() <= panel.pixels.size());
  GfxRenderer renderer(panel);
  renderer.begin();
  auto ascii = ubuntu_10_regular;
  ascii.intervalCount = 1;
  EpdFont primary(&ascii);
  renderer.insertFont(UI_10_FONT_ID, EpdFontFamily(&primary));
  renderer.insertFont(SMALL_FONT_ID, EpdFontFamily(&primary));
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
  renderer.setOrientation(static_cast<GfxRenderer::Orientation>(orientation));
  renderer.setClipRect(0, 0, renderer.getScreenWidth(), renderer.getScreenHeight());
  panel.inverted = inverted;
  panel.pixels.fill(0x99);
  if (!strcmp(mode, "owner-base") || !strcmp(mode, "owner-decline")) {
    checkSplash(profile, orientation, inverted, panel, renderer, label);
    return;
  }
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
  unsigned directRefusals = 0;
  if (vector) screenHeap::beginSequence();
  if (!strncmp(mode, "base", 4)) {
    paint();
  } else {
    SimpleScreenFonts fonts(renderer);
    PreparedScreenText runs(renderer);
    paint();
    const auto gold = panel.pixels;
    if (vector) {
      directRefusals = !fonts.prepareBands();
      assert(directRefusals && !runs.beginBand());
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
      assert(runs.beginBand());
      if (inverted) {
        paint();
        renderer.drawText(UI_10_FONT_ID, 16, 112, label);
      }
      // Omit all labels on normal polarity, consume an extra one on inverted polarity.
      assert(!runs.finishPass());
    }
  }
  if (vector) writeCapture(profile, orientation, inverted, panel, panel.pixels.data(), directRefusals, 0);
  assert(renderer.resolveTextFontId(UI_10_FONT_ID, label, EpdFontFamily::REGULAR) == fallback);
  if (clipped) {
    const auto visible = renderer.truncatedText(UI_10_FONT_ID, label, 37);
    assert(!visible.empty() &&
           renderer.resolveTextFontId(UI_10_FONT_ID, visible.c_str(), EpdFontFamily::REGULAR) == UI_10_FONT_ID);
  }
}

void check(TextProfile profile) {
  if (strcmp(profile.name, selected)) return;
  matched = true;
  for (int orientation = 0; orientation < 4; ++orientation)
    for (bool inverted : {false, true}) checkPair(profile, orientation, inverted);
}
}  // namespace

int profileFontPixels(const char* profile, const char* backend, const char* path) {
  if (!strcmp(backend, "partial-leak") || !strcmp(backend, "retained-bidi")) {
    screenHeap::beginPreparation();
    assert(xp_native_bidi_acquire(XP_BIDI_WORKSPACE_SIZE, XP_BIDI_WORKSPACE_ALIGNMENT));
    xp_native_bidi_release();
    screenHeap::endPreparation();
    screenHeap::requireReleased();
    if (!strcmp(backend, "retained-bidi")) return 0;
    screenHeap::beginPreparation();
    screenHeap::failAfter(1);
    void* first = ::operator new[](XP_BIDI_WORKSPACE_SIZE, std::nothrow);
    assert(first && !::operator new[](47, std::nothrow) && screenHeap::injected());
    screenHeap::endPreparation();
    screenHeap::requireReleased();
    ::operator delete[](first);
    return 0;
  }
  selected = profile;
  fontPath = path;
  mode = backend;
  visitTextProfiles(check);
  return matched ? 0 : 2;
}
