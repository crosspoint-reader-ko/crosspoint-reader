#pragma once

#include <functional>

#include "components/PreparedHeader.h"

void paintRemapHint(GfxRenderer&, const XpUiCommand&);

std::function<void(GfxRenderer&)> makePreviewPainter();

void paintLegacyPreview(GfxRenderer& renderer);
