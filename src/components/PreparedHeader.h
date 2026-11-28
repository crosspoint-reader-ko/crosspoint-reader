#pragma once

#include <FreeInkUIGfxRenderer.h>

#include "themes/BaseTheme.h"

// The enclosing presentation keeps its title and trailing label alive until all paints finish.
class PreparedHeader {
  freeink::ui::HeaderProps props{};
  freeink::ui::Rect band{};
#if defined(XP_FBF_COMPARE) && XP_FBF_COMPARE
  freeink::ui::DeviceContext device{};
#endif
  char percentage[8]{};
  char clock[10]{};

 public:
  PreparedHeader() = default;
  void capture(const GfxRenderer& renderer, Rect rect, const char* title, const char* subtitle, bool backButton);
  PreparedHeader(const PreparedHeader&) = delete;
  PreparedHeader& operator=(const PreparedHeader&) = delete;
  void paint(const GfxRenderer& renderer) const;
};
