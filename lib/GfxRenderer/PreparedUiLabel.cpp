#include "PreparedUiLabel.h"

#include <FreeInkUICore.h>
#include <Logging.h>
#include <Memory.h>
#include <xp_book_residual.h>

#include "PreparedTextLines.h"

#if defined(XP_APP_TEST) || (defined(XP_FBF_COMPARE) && XP_FBF_COMPARE)

namespace {
// A successful acquire retains the shared workspace for subsequent draws.
bool prepareBidi(const char* text) {
  if (!xp_book_bidi_should_shape(reinterpret_cast<const uint8_t*>(text))) return true;
  if (!xp_native_bidi_acquire(XP_BIDI_WORKSPACE_SIZE, XP_BIDI_WORKSPACE_ALIGNMENT)) return false;
  xp_native_bidi_release();
  return true;
}

struct Measurement {
  const GfxRenderer& renderer;
  int font;
  EpdFontFamily::Style style;

  static int width(void* context, const char* text) {
    const auto& m = *static_cast<Measurement*>(context);
    return m.renderer.getTextWidth(m.font, text, m.style);
  }
};
}  // namespace

bool PreparedUiLabel::allocateLines(size_t capacity, size_t lines) {
  const size_t textUnits = capacity / sizeof(Position) + (capacity % sizeof(Position) != 0);
  if (textUnits > SIZE_MAX / sizeof(Position) - lines) return false;
  const size_t units = lines + textUnits;
  positions = makeUniqueNoThrow<Position[]>(units);
  if (!positions) {
    LOG_ERR("FBF", "Cannot allocate %zu label bytes", units * sizeof(Position));
    return false;
  }
  bytes = reinterpret_cast<char*>(positions.get() + lines);
  return true;
}

bool PreparedUiLabel::preparePlain(const GfxRenderer& renderer, int id, int x, int y, const char* text, bool ink,
                                   EpdFontFamily::Style weight, bool clockwise) {
  count = 0;
  if (!text || !*text) return true;
  if (!clockwise && !prepareBidi(text)) return false;
  font = id;
  black = ink;
  rotated = clockwise;
  style = weight;
  const size_t length = strlen(text) + 1;
  if (!allocateLines(length, 1)) return false;
  memcpy(bytes, text, length);
  place(renderer, 0, x, y, bytes);
  count = 1;
  return true;
}

bool PreparedUiLabel::layout(const GfxRenderer& renderer, const char* text, int limit, int maxLines, bool wrap) {
  if (!prepareBidi(text)) return false;
  Measurement measurement{renderer, font, style};
  if (!rotated && measurement.width(&measurement, text) <= limit) {
    const size_t length = strlen(text) + 1;
    if (!allocateLines(length, 1)) return false;
    memcpy(bytes, text, length);
    count = 1;
    return true;
  }
  const size_t length = strlen(text);
  const size_t capacity = PreparedTextLines::capacity(length, wrap ? maxLines : 1);
  if (!capacity || !allocateLines(capacity, wrap ? std::min(length, static_cast<size_t>(maxLines)) : 1)) return false;
  return PreparedTextLines::emit(text, limit, maxLines, wrap, Measurement::width, &measurement, bytes, capacity, count);
}

bool PreparedUiLabel::prepare(const GfxRenderer& renderer, const XpUiCommand& command, const char* text,
                              bool clockwise) {
  count = 0;
  const auto& rect = command.rect;
  if (!command.max_lines) {
    return preparePlain(renderer, command.font, rect.x, rect.y, text, command.paint != 1,
                        static_cast<EpdFontFamily::Style>(command.style), clockwise);
  }
  if (!text || !*text || rect.w <= 0 || rect.h <= 0) return true;
  font = command.font;
  black = command.paint != 1;
  rotated = clockwise;
  style = (command.style & EpdFontFamily::BOLD) ? EpdFontFamily::BOLD : EpdFontFamily::REGULAR;
  if (!layout(renderer, text, rotated ? rect.h : rect.w, command.max_lines, !rotated && command.max_lines > 1))
    return false;
  const auto align = static_cast<freeink::ui::TextAlign>(command.align);
  const int height = renderer.getLineHeight(font);
  const char* line = bytes;
  if (rotated) {
    const int width = renderer.getTextWidth(font, line, style);
    int y = rect.y + width;
    if (align == freeink::ui::TextAlign::Center) y = rect.y + (rect.h + width) / 2;
    if (align == freeink::ui::TextAlign::Right) y = rect.y + rect.h;
    place(renderer, 0, rect.x + std::max(0, (rect.w - height) / 2), y, line);
    return true;
  }
  int y = rect.y + std::max(0, (rect.h - static_cast<int>(count) * height) / 2);
  for (size_t i = 0; i < count; ++i) {
    int x = rect.x;
    int lineY = y;
    if (align != freeink::ui::TextAlign::Left) {
      const int space = std::max(0, rect.w - renderer.getTextWidth(font, line, style));
      x += (align == freeink::ui::TextAlign::Center) ? space / 2 : space;
    }
    if (align == freeink::ui::TextAlign::Center && *line >= '0' && *line <= '9' && line[1] == '\0') {
      const auto& fonts = renderer.getFontMap();
      const auto family = fonts.find(font);
      if (family != fonts.end()) {
        const auto glyph = family->second.getGlyph(static_cast<uint32_t>(*line), style);
        if (glyph && glyph->width && glyph->height && glyph->width <= rect.w && glyph->height <= rect.h) {
          x = rect.x + (rect.w - glyph->width) / 2 - glyph->left;
          lineY = rect.y + (rect.h - glyph->height) / 2 + glyph->top - renderer.getFontAscenderSize(font);
        }
      }
    }
    place(renderer, i, x, lineY, line);
    line += strlen(line) + 1;
    y += height;
  }
  return true;
}

bool PreparedUiLabel::prepareNative(const GfxRenderer& renderer, int id, const char* text, int limit,
                                    const NativeBox& box) {
  count = 0;
  if (!text || !*text || limit <= 0) return true;
  font = id;
  style = EpdFontFamily::REGULAR;
  black = true;
  rotated = false;
  if (!layout(renderer, text, limit, box.height ? 2 : 1, box.height != 0)) return false;
  const int step = renderer.getTextHeight(font) + 2;
  int y = box.y;
  if (box.height) y += std::max(1, (box.height - static_cast<int>(count) * step + 2) / 2);
  const char* line = bytes;
  for (size_t i = 0; i < count; ++i) {
    int x = box.x;
    if (box.centerWidth) x += (box.centerWidth - renderer.getTextWidth(font, line, style)) / 2;
    place(renderer, i, x, y, line);
    y += step;
    line += strlen(line) + 1;
  }
  return true;
}

void PreparedUiLabel::place(const GfxRenderer& renderer, size_t index, int x, int y, const char* line) {
  const int resolved = renderer.resolveTextFontId(font, line, style);
  positions[index] = {x, y + renderer.glyphBaseline(font, resolved, rotated), resolved};
}

void PreparedUiLabel::draw(const GfxRenderer& renderer) const {
  const char* line = bytes;
  for (size_t i = 0; i < count; ++i) {
    const auto pos = positions[i];
    if (*line)
      renderer.drawPositionedGlyphRun(pos.font, pos.font != font, pos.x, pos.y, line, black, style,
                                      rotated ? BidiUtils::BidiBaseDir::LTR : BidiUtils::BidiBaseDir::AUTO, 0, rotated);
    line += strlen(line) + 1;
  }
}
#endif
