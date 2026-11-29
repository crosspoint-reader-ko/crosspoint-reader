#pragma once
#include <xp_app.h>
#include <xp_epub_session.h>

struct ResourceCallbacks {
  void* context;
  uint32_t (*query)(void*, uint8_t);
  uint32_t (*operation)(void*, const XpEpubPhysicalOp*);
  uint8_t (*prewarmBegin)(void*, XpEpubFontScan*);
  void (*prewarmFinish)(void*, XpEpubFontScan*);
  void (*prewarmDrop)(void*, XpEpubFontScan*);
  void (*window)(void*, uint8_t*, uint32_t);
  uint8_t (*source)(void*, void*);
  uint8_t* (*framebuffer)(void*, size_t*);
  uint32_t (*pageQuery)(void*, uint8_t);
  void (*pageCommand)(void*, uint8_t, uint32_t);
  void (*log)(void*, uint8_t, const uint8_t*, size_t);
  void (*paintFooter)(void*, void*) = nullptr;
};
extern "C" void* xp_epub_test_render_resources_create();
extern "C" void xp_epub_test_render_resources_destroy(void*);
extern "C" uint8_t xp_epub_test_render_resources_idle(void*);
extern "C" void xp_epub_test_render_resources_run(void*, const ResourceCallbacks*, const XpAppResources*,
                                                  const uint8_t*, size_t, uint8_t, int32_t);
