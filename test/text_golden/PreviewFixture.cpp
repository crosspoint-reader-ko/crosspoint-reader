#include <BoardConfig.h>
#include <GfxRenderer.h>
#include <PreparedScreenText.h>
#include <components/icons/bookmark.h>
#include <fontIds.h>
#include <xp_epub_session.h>

#include <cassert>
#include <cstdio>
#include <string>

#include "ChromeFixture.h"
#include "ScreenHeap.h"

namespace preview_fixture {
#define PREVIEW_RUSSIAN_TITLE
#include "StatusFixture.inc"
namespace legacy {
#include "LegacyStatus.inc"
}
static void configure() {
  screenHeap::watchWidth(localizedPreview("STR_EXAMPLE_BOOK"));
  auto& spec = SETTINGS.value;
  spec.showChapterPageCount = spec.showBookProgressPercent = spec.showBattery = spec.showBatteryPercent = true;
  spec.clockMode = CrossPointSettings::STATUS_BAR_CLOCK_LEFT;
  spec.progressBarMode = CrossPointSettings::STATUS_BAR_PROGRESS_BAR::BOOK_PROGRESS;
  spec.progressBarHeightPx = 2;
  SETTINGS.statusBarTitle = CrossPointSettings::STATUS_BAR_TITLE::BOOK_TITLE;
}
}  // namespace preview_fixture

std::function<void(GfxRenderer&)> makePreviewPainter() {
  preview_fixture::configure();
  return [preview = preview_fixture::PreparedStatusPreview{}](GfxRenderer& r) mutable { preview.paint(r); };
}

void paintLegacyPreview(GfxRenderer& renderer) {
  preview_fixture::configure();
  auto& theme = preview_fixture::UITheme::getInstance();
  const auto height = theme.getMetrics().buttonHintsHeight;
  preview_fixture::legacy::drawStatusBar(renderer, 75, 8, 32, preview_fixture::localizedPreview("STR_EXAMPLE_BOOK"),
                                         height, 0, false, false, false);
  renderer.drawCenteredText(UI_10_FONT_ID, renderer.getScreenHeight() - theme.getStatusBarHeight() - height - 40,
                            "STR_PREVIEW");
}
