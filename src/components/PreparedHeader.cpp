#include "PreparedHeader.h"

#include <cstdio>
#if defined(XP_FBF_COMPARE) && XP_FBF_COMPARE
#include <PreparedGfxTarget.h>
#endif

#include "UIScale.h"

namespace fui = freeink::ui;

void PreparedHeader::capture(const GfxRenderer& renderer, Rect rect, const char* title, const char* subtitle,
                             bool backButton) {
  const auto fonts = uiScaleSpec();
  fui::GfxRendererTarget target(renderer);
  target.setFont(fui::GfxRendererTarget::FONT_BODY, fonts.bodyFontId);
#if defined(XP_FBF_COMPARE) && XP_FBF_COMPARE
  device = target.deviceContext();
#endif
  band = BaseTheme::prepareHeader(renderer, rect, title, subtitle, backButton, target, props);
  if (props.status.battery.label) {
    snprintf(percentage, sizeof(percentage), "%s", props.status.battery.label);
    props.status.battery.label = percentage;
  }
  if (props.status.clockText) {
    snprintf(clock, sizeof(clock), "%s", props.status.clockText);
    props.status.clockText = clock;
  }
}

void PreparedHeader::paint(const GfxRenderer& renderer) const {
  const auto fonts = uiScaleSpec();
#if defined(XP_FBF_COMPARE) && XP_FBF_COMPARE
  PreparedGfxTarget target(renderer, SMALL_FONT_ID, fonts.bodyFontId, fonts.titleFontId, SMALL_FONT_ID);
  static constexpr fui::InputSnapshot input{};
  fui::InteractionBuffer<1> hits;
  fui::Frame<1> frame(target.targetForPass(), device, input, hits);
  fui::header(frame, band, props);
#else
  fui::GfxRendererFrame<1> ui(renderer, SMALL_FONT_ID, fonts.bodyFontId, fonts.titleFontId);
  ui.target.setFont(fui::GfxRendererTarget::FONT_LABEL, SMALL_FONT_ID);
  fui::header(ui.frame, band, props);
#endif
}
