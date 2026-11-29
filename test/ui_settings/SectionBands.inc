#include <cstring>

#include "BandComparison.h"
void textGoldenGlyph(const EpdFontFamily&, uint32_t, int, int, EpdFontFamily::Style) {}
void textGoldenScaled(int, uint32_t, int, int, EpdFontFamily::Style) {}
int main() {
  HalDisplay panel;
  GfxRenderer renderer(panel);
  renderer.begin();
  static EpdFont regular(&ubuntu_10_regular), bold(&ubuntu_10_bold);
  static EpdFont body(&ubuntu_12_regular), bodyBold(&ubuntu_12_bold);
  renderer.insertFont(UI_10_FONT_ID, EpdFontFamily(&regular, &bold));
  renderer.insertFont(SMALL_FONT_ID, EpdFontFamily(&regular, &bold));
  renderer.insertFont(UI_12_FONT_ID, EpdFontFamily(&body, &bodyBold));
  FontDecompressor decompressor;
  assert(decompressor.init());
  FontCacheManager fonts(renderer.getFontMap(), renderer.getSdCardFonts(), renderer.getTtfFonts());
  fonts.setFontDecompressor(&decompressor);
  renderer.setFontCacheManager(&fonts);
  SETTINGS.uiTheme = CrossPointSettings::CLASSIC;
  MappedInputManager input{renderer};
  constexpr const char* titles[] = {"System", "Display", "Reader", "Controls", "Library", "Connectivity"};
  static_assert(std::size(titles) == XP_UI_SETTINGS_SECTION_COUNT);
  for (int section = 0; section < XP_UI_SETTINGS_SECTION_COUNT; section++) {
    SettingsActivity owner(renderer, input, static_cast<SettingsSection>(section));
    owner.onEnter();
    assert(std::strcmp(owner.headerTitle(), titles[section]) == 0);
    XpUiScene scene{};
    assert(owner.buildRustScene(scene) && owner.listCount() > 0);
    auto resources = owner.resources();
    auto paint = owner.rustResources();
    const auto hints = owner.footerLabels();
    const char* labels[] = {hints.btn1, hints.btn2, hints.btn3, hints.btn4};
    compareChromeBands(renderer, panel, scene, paint, 0x80000001u, 0x80000002u, owner.headerTitle(), false,
                       XP_UI_SETTINGS_SECTION, &resources, labels);
    printf("Section %s passed both polarities and 32 prepared strips per full refresh\n", owner.headerTitle());
    owner.onExit();
  }
}
