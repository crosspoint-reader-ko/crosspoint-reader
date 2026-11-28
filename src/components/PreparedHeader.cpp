#include "PreparedHeader.h"

#include <cstdio>

#include "UIScale.h"

namespace fui = freeink::ui;

void PreparedHeader::capture(const GfxRenderer& renderer, Rect rect, const char* title, const char* subtitle,
                             bool backButton) {
  const auto fonts = uiScaleSpec();
  fui::GfxRendererTarget target(renderer);
  target.setFont(fui::GfxRendererTarget::FONT_BODY, fonts.bodyFontId);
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
  fui::GfxRendererFrame<1> ui(renderer, SMALL_FONT_ID, fonts.bodyFontId, fonts.titleFontId);
  ui.target.setFont(fui::GfxRendererTarget::FONT_LABEL, SMALL_FONT_ID);
  fui::header(ui.frame, band, props);
}
