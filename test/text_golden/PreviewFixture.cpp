#include <BoardConfig.h>
#include <GfxRenderer.h>
#include <components/icons/bookmark.h>
#include <fontIds.h>
#include <xp_epub_session.h>

#include <cassert>
#include <cstdio>
#include <string>

#include "ChromeFixture.h"

namespace preview_fixture {
#include "StatusFixture.inc"
}

void withPreviewFixture(const std::function<void(const std::function<void(GfxRenderer&)>&)>& run) {
  preview_fixture::PreparedStatusPreview preview;
  run([&](GfxRenderer& renderer) { preview.paint(renderer); });
}
