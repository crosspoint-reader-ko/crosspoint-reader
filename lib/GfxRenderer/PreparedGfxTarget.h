#pragma once

#include <FreeInkUIGfxRenderer.h>

#include "PreparedScreenText.h"

// SDK widgets use the text positions and metric results saved during preparation.
class PreparedGfxTarget final : public freeink::ui::DrawTarget {
  using Target = freeink::ui::GfxRendererTarget;
  using Rect = freeink::ui::Rect;
  using Paint = freeink::ui::Paint;
  using Point = freeink::ui::Point;
  using FontId = freeink::ui::FontId;
  using TextStyle = freeink::ui::TextStyle;
  const GfxRenderer& renderer;
  Target target;
  int fonts[4];

 public:
  PreparedGfxTarget(const GfxRenderer& renderer, int small, int body, int title, int label)
      : renderer(renderer), target(renderer), fonts{small, body, title, label} {
    for (FontId slot = 0; slot < Target::FONT_SLOTS; ++slot) target.setFont(slot, fonts[slot]);
  }

  freeink::ui::DrawTarget& targetForPass() {
    if (PreparedScreenText::preparingOrReplaying(renderer)) return *this;
    return target;
  }
  freeink::ui::DeviceContext deviceContext() const { return target.deviceContext(); }
  Rect clipRect() const override { return target.clipRect(); }
  bool setClipRect(Rect rect) override { return target.setClipRect(rect); }
  freeink::ui::Size measureText(FontId slot, const char* value, TextStyle style) const override {
    bool measure;
    auto* metric = PreparedScreenText::widgetMetric(renderer, PreparedScreenText::MetricKind::Size, measure);
    if (!metric) return {};
    if (measure) {
      const auto size = target.measureText(slot, value, style);
      metric->value = {0, 0, size.width, size.height};
    }
    return {metric->value.width, metric->value.height};
  }
  int16_t lineHeight(FontId slot) const override {
    bool measure;
    auto* metric = PreparedScreenText::widgetMetric(renderer, PreparedScreenText::MetricKind::LineHeight, measure);
    if (!metric) return 0;
    if (measure) metric->value.height = target.lineHeight(slot);
    return metric->value.height;
  }
  Rect inkBounds(FontId slot, const char* value, TextStyle style) const override {
    bool measure;
    auto* metric = PreparedScreenText::widgetMetric(renderer, PreparedScreenText::MetricKind::InkBounds, measure);
    if (!metric) return {};
    if (measure) metric->value = target.inkBounds(slot, value, style);
    return metric->value;
  }
  void fill(Rect rect, Paint paint, uint8_t radius, uint8_t corners) override {
    target.fill(rect, paint, radius, corners);
  }
  void stroke(Rect rect, Paint paint, uint8_t width, uint8_t radius, uint8_t corners) override {
    target.stroke(rect, paint, width, radius, corners);
  }
  void line(Point from, Point to, uint8_t width, Paint paint) override { target.line(from, to, width, paint); }
  void triangle(Point a, Point b, Point c, Paint paint) override { target.triangle(a, b, c, paint); }
  void bitmap(Rect rect, freeink::ui::BitmapRef bitmap, freeink::ui::BitmapMode mode, Paint foreground,
              freeink::ui::Rotation rotation) override {
    target.bitmap(rect, bitmap, mode, foreground, rotation);
  }
  void text(Rect rect, const char* value, TextStyle style) override {
    XpUiCommand command{};
    command.rect = {rect.x, rect.y, rect.width, rect.height};
    command.font = fonts[style.font < Target::FONT_SLOTS ? style.font : Target::FONT_BODY];
    command.style = style.bold ? EpdFontFamily::BOLD : EpdFontFamily::REGULAR;
    command.align = static_cast<uint8_t>(style.align);
    command.max_lines = std::max<uint8_t>(1, style.maxLines);
    command.paint = style.inverted || style.color == freeink::ui::Color::White;
    PreparedScreenText::paint(renderer, command, value, style.rotation == freeink::ui::Rotation::CW90);
  }
};
