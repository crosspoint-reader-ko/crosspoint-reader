#pragma once

#include <xp_ui.h>

#include <memory>

#include "MappedInputManager.h"
#include "PreparedHeader.h"
#if FREEINK_DEVICE_X3 || defined(XP_APP_TEST)
#include "SimpleScreenFonts.h"
#endif

#if defined(XP_FBF_COMPARE) && XP_FBF_COMPARE
#include <PreparedScreenText.h>
#endif

struct PreparedStatusPreview;

class SimpleScreenPresentation {
 public:
  enum class Result { Unavailable, Painted, Rejected };

  struct Footer {
    const void* owner;
    MappedInputManager::Labels (*labels)(const void*);
  };

 private:
  GfxRenderer& renderer;
  const XpUiScene& scene;
#if FREEINK_DEVICE_X3 || defined(XP_APP_TEST)
  SimpleScreenFonts fonts{renderer};
#endif
  XpUiPaint source;
  uint32_t headerId, footerId;
  Footer footer;
  MappedInputManager::Labels hints{};
  const BaseTheme* footerTheme = nullptr;
  std::unique_ptr<PreparedHeader> header;
  const char* headerTitle = nullptr;
  const char* headerSubtitle = nullptr;
  bool headerBackButton = false;
  bool headerCaptured = false;
  bool buffered = false;
  std::unique_ptr<PreparedStatusPreview> preview;
  bool portraitFooterClip = false;
  bool chromeClip = false;
#if defined(XP_FBF_COMPARE) && XP_FBF_COMPARE
  PreparedScreenText text{renderer};
  std::unique_ptr<uint8_t[]> comparisonBand;
  uint8_t* reference = nullptr;
  int previousRow = 0;
  int comparisonRows = 0;
  unsigned comparedBands = 0;
#endif
  static uint8_t valid(void*, uint32_t, uint32_t);
  static void paintResource(void*, const XpGlyphTarget*, const XpUiCommand*, XpUiRect);

 public:
  SimpleScreenPresentation(GfxRenderer& renderer, const XpUiScene& scene, XpUiPaint source, uint32_t headerId,
                           uint32_t footerId, Footer footer);
  ~SimpleScreenPresentation();
  bool prepareHeader(const char* title, const char* subtitle, bool backButton);
  bool paintBuffered();
  bool prepareBands();
  bool paintBand(const XpGlyphTarget& target);
  void paintChrome(const XpUiCommand& command, XpUiRect clip);
  void useSceneChromeClip() { chromeClip = true; }
  void setPortraitFooterClip() { portraitFooterClip = true; }
#if defined(XP_FBF_COMPARE) && XP_FBF_COMPARE
  bool beginComparison();
  bool nextComparisonBand();
  void endComparison();
#endif
};
