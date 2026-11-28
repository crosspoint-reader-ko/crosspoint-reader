#pragma once
#include <GfxRenderer.h>

#include <functional>
void paintOwnerBaseHeader(GfxRenderer&, const XpUiCommand&, const char*, const char*);
void paintOwnerBaseHints(GfxRenderer&, const char*, const char*, const char*, const char*,
                         const XpUiRect* clip = nullptr);
void checkOwnerRestored();
void runAppPixelMatrix(GfxRenderer&, HalDisplay&, const char* screen, bool hasHeader, const std::function<void()>&);
void runAppOverlay(GfxRenderer&, HalDisplay&, const std::function<void()>&);
extern "C" size_t xp_test_scene_publications();
void checkAppPublicationBeforeRefresh();
uint8_t paintAppFallback(const XpUiScene*, const XpUiPaint*);
