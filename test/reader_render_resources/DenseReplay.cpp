#include <algorithm>
#include <array>
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <set>
#include <string>
#include <vector>

#include "../../lib/EpdFont/EpdFontData.h"
#include "ResourceCallbacks.h"
#include "legacy_render_wire.h"
#include "xp_page_paint.h"

namespace {
constexpr int stride = 99, height = 528, width = stride * 8;
using Frame = std::array<uint8_t, stride * height>;
std::array<Frame, 3> output, expected;
Frame mirror;
XpLoadedFonts fonts;
const void* fontOwner = &fonts;
uint32_t generation;
unsigned orientation, mode, installed, transfers, footerPaints, samples, publications;
size_t largestRequest;
unsigned requests, failRequest, declined;
std::set<uint8_t*> live;
int origin, bandRows, footerY;
bool scanning, footerOverlap;
uint8_t* band;
XpDisplaySource* source;
std::vector<uint8_t> arena;
std::vector<std::string> refusals;

int logicalWidth() { return orientation % 2 ? width : height; }
int logicalHeight() { return orientation % 2 ? height : width; }
XpPageTarget target(uint8_t* pixels, int y, int rows, bool strip, unsigned plane) {
  XpPageTarget t{};
  t.fonts = &fonts;
  t.glyphs = {pixels,
              static_cast<uint32_t>(rows * stride),
              width,
              height,
              stride,
              y,
              rows,
              {0, 0, logicalWidth(), logicalHeight()},
              static_cast<uint8_t>(orientation),
              static_cast<uint8_t>(plane),
              0,
              static_cast<uint8_t>(strip),
              0};
  return t;
}
void page(XpPageTarget& t) {
  XpPagePaint request{};
  request.font = 24;
  request.x = 7;
  request.y = 11;
  assert(xp_page_paint(arena.data(), arena.size(), &t, &request) == 0);
}

// Draw the same three footer operations in logical coordinates on each target.
void footer(XpPageTarget& t) {
  for (int x = 18; x < 80; ++x) {
    for (int y = footerY + 2; y < footerY + 10; ++y) {
      if (x % 3 == 2) continue;  // Transparent.
      int px = x, py = y;
      switch (t.glyphs.orientation) {
        case 0:
          px = y;
          py = height - 1 - x;
          break;
        case 1:
          px = width - 1 - x;
          py = height - 1 - y;
          break;
        case 2:
          px = width - 1 - y;
          py = x;
          break;
      }
      if (py < t.glyphs.originY || py >= t.glyphs.originY + t.glyphs.rows) continue;
      auto& byte = t.glyphs.buffer[(py - t.glyphs.originY) * t.glyphs.stride + px / 8];
      const uint8_t mask = 128 >> (px % 8);
      if (x % 3 == 0)
        byte |= mask;  // Opaque white.
      else
        byte &= ~mask;  // Opaque black.
    }
  }
}
void word16(std::vector<uint8_t>& bytes, int value) {
  bytes.push_back(value & 255);
  bytes.push_back((static_cast<unsigned>(value) >> 8) & 255);
}
void fixture(unsigned lines, bool reversed = false) {
  // One 48-glyph word per line, drawn in coincident regular/bold pairs.
  std::vector<uint8_t> wire;
  word16(wire, lines);
  for (unsigned i = 0; i < lines; ++i) {
    const int y = i < 2 ? (footerOverlap ? footerY - 11 : 67) : static_cast<int>((i / 2) * 37) % (logicalHeight() - 70);
    wire.push_back(1);
    word16(wire, i < 2 ? 0 : static_cast<int>((i / 2) * 43) % (logicalWidth() - 150) - 9);
    word16(wire, y);
    word16(wire, 1);
    wire.push_back(0);
    word16(wire, 49);
    word16(wire, 65535);
    wire.insert(wire.end(), 12, 0);
    wire.push_back((i % 2) ^ reversed);
    for (int j = 0; j < 48; ++j) wire.push_back('A' + j % 4);
    wire.push_back(0);
    wire.insert(wire.end(), 4 + 28 + 1, 0);
  }
  wire.insert(wire.end(), 4, 0);
  XpPageInfo info{};
  assert(xp_page_arena_size(wire.data(), wire.size(), &info) == 0);
  arena.resize(info.arena_size);
  assert(xp_page_decode(wire.data(), wire.size(), 37, arena.data(), arena.size(), &info) == 0);
}
struct Face {
  std::array<EpdGlyph, 4> glyphs{};
  std::array<uint8_t, 48> bitmap{};
  EpdUnicodeInterval interval{'A', 'D', 0};
  EpdFontData font{};
  const void* slot = &font;
  explicit Face(bool two) {
    for (unsigned i = 0; i < glyphs.size(); ++i) {
      glyphs[i] = {static_cast<uint8_t>(3 + i % 2), 6, 48, -1, 5, 12, i * 12};
      for (unsigned j = 0; j < 12; ++j) bitmap[i * 12 + j] = two ? (0x99 ^ (i * j)) : (0xeb ^ (i + j));
    }
    font.bitmap = bitmap.data();
    font.glyph = glyphs.data();
    font.intervals = &interval;
    font.intervalCount = 1;
    font.ascender = 6;
    font.advanceY = 8;
    font.is2Bit = two;
  }
};
uint32_t query(void*, uint8_t op) {
  switch (op) {
    case XP_EPUB_RENDER_IS_X3:
    case XP_EPUB_RENDER_IS_UC8253:
      return 1;
    case XP_EPUB_RENDER_WIDTH_BYTES:
      return stride;
    case XP_EPUB_RENDER_WIDTH:
      return width;
    case XP_EPUB_RENDER_HEIGHT:
      return height;
    case XP_EPUB_RENDER_MODE:
      return mode;
    case XP_EPUB_RENDER_IS_BW:
      return mode == 0;
    case XP_EPUB_RENDER_MAX_BLOCK:
    case XP_EPUB_RENDER_FREE_HEAP:
      return 180000;
    case XP_EPUB_RENDER_OVERLAY_CAPS:
      return 3;
    default:
      return 0;
  }
}
uint32_t operation(void*, const XpEpubPhysicalOp* op) {
  switch (op->kind) {
    case XP_EPUB_RENDER_MODE_SET:
      mode = op->mode;
      break;
    case XP_EPUB_RENDER_STRIP_BEGIN:
      band = op->buffer;
      origin = op->y;
      bandRows = op->rows;
      break;
    case XP_EPUB_RENDER_STRIP_END:
      band = nullptr;
      break;
    case XP_EPUB_RENDER_CLEAR:
      std::fill_n(band ? band : mirror.data(), band ? bandRows * stride : mirror.size(), op->value);
      break;
    case XP_EPUB_RENDER_GRAY_BASE:
      if (source) {
        for (int y = 480; y >= 0; y -= 80) {
          const int rows = std::min(80, height - y);
          assert(source->paint(source->ctx, source->scratch, y, rows) == 0);
          std::copy_n(source->scratch, rows * stride, output[0].begin() + y * stride);
        }
        assert(mirror == output[0]);
      } else
        output[0] = mirror;
      ++transfers;
      break;
    case XP_EPUB_RENDER_WRITE_PLANE:
      assert(op->mode == 1 || op->mode == 2);
      std::copy_n(op->buffer, op->rows * stride, output[op->mode].begin() + op->y * stride);
      ++transfers;
      break;
  }
  return 1;
}
XpPageTarget current() {
  return target(band ? band : mirror.data(), band ? origin : 0, band ? bandRows : height, band, mode);
}
ResourceCallbacks callbacks() {
  ResourceCallbacks c{};
  c.query = query;
  c.operation = operation;
  c.prewarmBegin = [](void*, XpEpubFontScan*) -> uint8_t {
    scanning = true;
    return 1;
  };
  c.prewarmFinish = [](void*, XpEpubFontScan*) { scanning = false; };
  c.prewarmDrop = [](void*, XpEpubFontScan*) {};
  c.framebuffer = [](void*, size_t* len) {
    *len = mirror.size();
    return mirror.data();
  };
  c.window = [](void*, uint8_t*, uint32_t) {};
  c.source = [](void*, void* ptr) -> uint8_t {
    source = static_cast<XpDisplaySource*>(ptr);
    if (source) {
      assert(transfers == 0);
      ++installed;
    }
    return 1;
  };
  c.pageQuery = [](void*, uint8_t op) -> uint32_t {
    if (op == XP_UI_READER_RENDER_TEXT_AA) return 1;
    if (op == XP_UI_READER_RENDER_COUNTER || op == XP_UI_READER_RENDER_FREQUENCY) return 3;
    return 0;
  };
  c.pageCommand = [](void*, uint8_t op, uint32_t reuse) {
    if (scanning) return;
    auto t = current();
    if (op == XP_UI_READER_RENDER_PAGE) page(t);
    if (op != XP_UI_READER_RENDER_STATUS) return;
    if (reuse == 0) footer(t);
    if (reuse == 3) ++samples;
    if (reuse == 4) ++publications;
  };
  c.paintFooter = [](void*, void* raw) {
    if (scanning) return;
    ++footerPaints;
    footer(*static_cast<XpPageTarget*>(raw));
  };
  c.log = [](void*, uint8_t, const uint8_t* bytes, size_t n) {
    std::string message(reinterpret_cast<const char*>(bytes), n);
    if (message.find("Band refusal: ") == 0) {
      assert(transfers == 0 && live.empty());
      refusals.push_back(message.substr(14));
    }
  };
  return c;
}
void check(const XpAppResources& resources, unsigned lines, bool overflow, unsigned fail = 0) {
  fixture(lines);
  for (unsigned p = 0; p < 3; ++p) {
    expected[p].fill(p ? 0 : 255);
    auto t = target(expected[p].data(), 0, height, false, p);
    page(t);  // Independent full-page paint never calls GrayPlan.
    if (p == 0) {
      auto before = expected[0];
      footer(t);
      bool white = false, black = false;
      for (size_t i = 0; i < before.size(); ++i) {
        white |= (expected[0][i] & ~before[i]) != 0;
        black |= (~expected[0][i] & before[i]) != 0;
      }
      assert(white == footerOverlap && black);
    }
  }
  assert(expected[1] != Frame{} && expected[2] != Frame{} && expected[1] != expected[2]);
  fixture(lines, true);
  Frame reversed{};
  auto t = target(reversed.data(), 0, height, false, 1);
  page(t);
  assert(reversed != expected[1]);  // Gray-plane overlap distinguishes painting order.
  fixture(lines);
  mirror.fill(255);
  for (auto& f : output) f.fill(0xa5);
  installed = transfers = footerPaints = samples = publications = mode = 0;
  largestRequest = requests = declined = 0;
  failRequest = fail;
  assert(live.empty());
  refusals.clear();
  const auto c = callbacks();
  auto* owner = xp_epub_test_render_resources_create();
  xp_epub_test_render_resources_run(owner, &c, &resources, arena.data(), arena.size(), 1, footerY);
  xp_epub_test_render_resources_destroy(owner);
  assert(transfers == 15 && !source && output == expected && live.empty());
  if (fail) {
    const char* reason = fail == 4 ? "status-target" : "plan-allocation";
    assert(declined == 1 && installed == 0 && refusals == std::vector<std::string>{reason});
    assert(footerPaints == (fail == 4 ? 1u : 2u));
  } else if (overflow) {
    assert(installed == 0 && refusals == std::vector<std::string>{"plan-capacity"});
  } else {
    // Growing the pointer-per-glyph plan would hide a missing packed retry.
    assert(largestRequest < 13 * 1024);
    assert(installed == 1 && refusals.empty() && footerPaints == (footerOverlap ? 2u : 1u) && samples == 1 &&
           publications == 1);
  }
}
}  // namespace

extern "C" uint8_t xp_native_render_target(XpPageTarget* out, XpUiPaint*) {
  *out = current();
  return 1;
}
int main(int argc, char** argv) {
  assert(argc == 1 || (argc == 2 && std::string(argv[1]) == "--footer-overlap"));
  footerOverlap = argc == 2;
  Face mono(false), gray(true);
  xp_font_registry_init(&fonts, &generation, nullptr);
  XpRegisteredFont f{};
  f.id = 24;
  f.slots[0] = &gray.slot;
  f.slots[1] = &mono.slot;
  assert(xp_font_registry_update(&fonts, XP_FONT_REGISTER, &f));
  XpAppResources resources{};
  resources.buffer_allocate = [](uint8_t, size_t n) {
    largestRequest = std::max(largestRequest, n);
    if (++requests == failRequest) {
      ++declined;
      assert(!source && transfers == 0);
      return static_cast<uint8_t*>(nullptr);
    }
    auto* block = static_cast<uint8_t*>(std::malloc(n));
    assert(block && live.insert(block).second);
    return block;
  };
  resources.buffer_release = [](uint8_t, uint8_t* b) {
    assert(live.erase(b) == 1);
    std::free(b);
  };
  resources.font_owner = &fontOwner;
  for (orientation = 0; orientation < 4; ++orientation) {
    footerY = logicalHeight() - 17;
    check(resources, 32, false);
    check(resources, 48, true);
    if (footerOverlap) {
      check(resources, 32, false, 4);  // Paired mask, after discarding the first plan.
      check(resources, 32, false, 5);  // Rebuilt plan, after painting both backgrounds.
      std::printf("orientation=%u: both overlap allocations refused before transfer, all three planes equal\n",
                  orientation);
    }
    std::printf("orientation=%u: 1536 admitted, 2304 refused, all three planes equal\n", orientation);
  }
  xp_font_registry_drop(&fonts);
}
