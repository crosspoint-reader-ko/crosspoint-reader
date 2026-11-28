#pragma once

#include <functional>

#include "components/PreparedHeader.h"

void paintRemapHint(GfxRenderer&, const XpUiCommand&);

void withPreviewFixture(const std::function<void(const std::function<void(GfxRenderer&)>&)>& run);
