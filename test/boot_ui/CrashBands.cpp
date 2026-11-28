#include <fontIds.h>
#include <xp_ui_boot.h>

#include <cassert>

#include "BandComparison.h"
#include "components/themes/BaseTheme.h"

namespace {
const char* line(uint32_t handle) {
  if (handle == XP_UI_BOOT_REASON) return "Reason";
  if (handle >= XP_UI_BOOT_PANIC && handle < XP_UI_BOOT_PANIC + 2)
    return handle == XP_UI_BOOT_PANIC ? "Panic reason" : "Register dump";
  if (handle >= XP_UI_BOOT_DESCRIPTION && handle < XP_UI_BOOT_DESCRIPTION + 2)
    return handle == XP_UI_BOOT_DESCRIPTION ? "The device restarted." : "Press Back to continue.";
  return nullptr;
}
}  // namespace

void testCrashBands(GfxRenderer& renderer, HalDisplay& display) {
  const XpUiBootMetrics metrics{&renderer, [](void* p, uint32_t id, int32_t font, uint8_t style) -> int32_t {
                                  return static_cast<GfxRenderer*>(p)->getTextWidth(
                                      font, line(id), static_cast<EpdFontFamily::Style>(style));
                                }};
  const XpUiPaint body{&renderer, nullptr, nullptr,
                       [](void*, uint32_t, uint32_t generation) -> uint8_t { return generation == 1; },
                       [](void* p, const XpGlyphTarget*, const XpUiCommand* c, XpUiRect clip) {
                         const char* text = line(c->resource);
                         assert(text);
                         static_cast<GfxRenderer*>(p)->drawUiText(*c, clip, text);
                       }};
  for (int orientation = 0; orientation < 4; ++orientation) {
    renderer.setOrientation(static_cast<GfxRenderer::Orientation>(orientation));
    renderer.setClipRect(0, 0, renderer.getScreenWidth(), renderer.getScreenHeight());
    XpUiBootLayout layout{};
    layout.screen = {0, 0, static_cast<int16_t>(renderer.getScreenWidth()),
                     static_cast<int16_t>(renderer.getScreenHeight())};
    layout.title_font = UI_10_FONT_ID;
    layout.small_font = SMALL_FONT_ID;
    layout.error_font = UI_12_FONT_ID;
    layout.side_padding = BaseMetrics::values.contentSidePadding;
    layout.top_padding = BaseMetrics::values.topPadding;
    layout.spacing = BaseMetrics::values.verticalSpacing;
    layout.header_height = BaseMetrics::values.headerHeight;
    layout.line_height = renderer.getLineHeight(layout.title_font);
    layout.view = XP_UI_BOOT_CRASH;
    layout.refresh = XP_UI_FAST;
    layout.description_lines = layout.panic_lines = 2;
    XpUiCommand commands[24]{};
    const XpUiBuffer arena{commands, nullptr, 24, 0};
    XpUiScene scene{};
    assert(xp_ui_boot_view(&layout, &metrics, &arena, &scene));
    compareChromeBands(renderer, display, scene, body, XP_UI_BOOT_HEADER, XP_UI_BOOT_HINTS, "Crash report", true);
  }
}
