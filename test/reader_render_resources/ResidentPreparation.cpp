#include <algorithm>
#include <array>
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <map>
#include <string>
#include <string_view>
#include <vector>

#include "PanelCapture.h"
#include "ResourceCallbacks.h"
#include "legacy_render_wire.h"
#include "xp_app.h"
#include "xp_epub_session.h"
#include "xp_ffi.h"
#include "xp_page_paint.h"

namespace {
constexpr unsigned stride = 99, height = 528;
std::array<uint8_t, stride * height> frame;
PanelCapture* capture;
XpLoadedFonts fonts;
const void* fontAddress = &fonts;
uint32_t generation = 0;
std::vector<size_t> requests;
std::vector<std::string> reasons;
unsigned rejectAt, allocations, refusals, installs, accepted;
size_t framesAtInstall;
unsigned detaches, publications;
bool referenceSecond;
bool compareWaveforms, textAA = true, coldPanel;
unsigned counter = 3, residentOperations;
unsigned scanSamples, visibleSamples, clocks, batteries, notes;
unsigned plane, row, rows;
uint8_t* band;
bool scanning, rejectedSource, changedBeforePin;
std::array<uint8_t, 4> statusBytes;
std::map<uint8_t*, size_t> live;
uint8_t* allocate(uint8_t domain, size_t bytes) {
  assert(domain == XP_APP_MEMORY_DEFAULT);
  requests.push_back(bytes);
  if (++allocations == rejectAt) {
    ++refusals;
    return nullptr;
  }
  auto* p = static_cast<uint8_t*>(std::malloc(bytes));
  assert(p && live.emplace(p, bytes).second);
  return p;
}
void release(uint8_t domain, uint8_t* p) {
  assert(domain == XP_APP_MEMORY_DEFAULT && live.erase(p) == 1);
  std::free(p);
}
uint32_t query(void*, uint8_t kind) {
  switch (kind) {
    case XP_EPUB_RENDER_IS_X3:
    case XP_EPUB_RENDER_IS_UC8253:
      return 1;
    case XP_EPUB_RENDER_OVERLAY_CAPS:
      return 3;
    case XP_EPUB_RENDER_WIDTH_BYTES:
      return stride;
    case XP_EPUB_RENDER_HEIGHT:
      return height;
    case XP_EPUB_RENDER_MAX_BLOCK:
    case XP_EPUB_RENDER_FREE_HEAP:
      return 180000;
    case XP_EPUB_RENDER_WIDTH:
      return stride * 8;
    case XP_EPUB_RENDER_MODE:
      return plane;
    case XP_EPUB_RENDER_IS_BW:
      return !plane;
    default:
      return 0;
  }
}
uint32_t operation(void*, const XpEpubPhysicalOp* op) {
  switch (op->kind) {
    case XP_EPUB_RENDER_MODE_SET:
      plane = op->mode;
      break;
    case XP_EPUB_RENDER_STRIP_BEGIN:
      band = op->buffer;
      row = op->y;
      rows = op->rows;
      break;
    case XP_EPUB_RENDER_STRIP_END:
      band = nullptr;
      break;
    case XP_EPUB_RENDER_CLEAR:
      std::fill_n(band ? band : frame.data(), band ? rows * stride : frame.size(), op->value);
      break;
    case XP_EPUB_RENDER_DISPLAY:
      capture->operation(XP_DISPLAY_OP_DISPLAY, frame.data(), frame.size(), op->mode == XP_UI_HALF ? 1 : 2);
      break;
    case XP_EPUB_RENDER_PRECONDITION:
      capture->operation(XP_DISPLAY_OP_GRAY_PRECONDITION, nullptr, 0);
      break;
    case XP_EPUB_RENDER_GRAY_BASE:
      capture->operation(XP_DISPLAY_OP_GRAY_BASE, frame.data(), frame.size(), op->mode == XP_UI_HALF ? 1 : 2);
      break;
    case XP_EPUB_RENDER_CLEANUP:
      capture->operation(XP_DISPLAY_OP_GRAY_CLEANUP, frame.data(), frame.size());
      break;
    case XP_EPUB_RENDER_WRITE_PLANE:
      capture->operation(XP_DISPLAY_OP_GRAY_STRIP, op->buffer, op->rows * stride, op->mode == 1 ? 0 : 1, op->y,
                         op->rows);
      break;
    case XP_EPUB_RENDER_WAIT:
      capture->operation(XP_DISPLAY_OP_DISPLAY_FINISH, frame.data(), frame.size());
      break;
    case XP_EPUB_RENDER_GRAY_DISPLAY:
      capture->operation(XP_DISPLAY_OP_GRAY_DISPLAY, frame.data(), frame.size());
      break;
  }
  return 1;
}
void command(void*, uint8_t cmd, uint32_t reuse) {
  if (cmd != XP_UI_READER_RENDER_STATUS) return;
  if (reuse == 4) {
    ++publications;
    return;
  }
  if (reuse == 2) {
    if (!scanning) ++generation;  // A footer font lookup may change the generation.
    return;
  }
  if (scanning) {
    ++scanSamples;
  } else {
    ++visibleSamples;
    if (referenceSecond && visibleSamples == 1) {
      ++clocks;
      ++batteries;
      ++notes;
    }
  }
  statusBytes = {static_cast<uint8_t>(10 + ++clocks), static_cast<uint8_t>(90 - ++batteries),
                 static_cast<uint8_t>(++notes % 3), 0};
  // This title fits in the fixture heap until either resident buffer is reserved.
  size_t available = 4096;
  for (const auto& block : live) available -= std::min(available, block.second);
  if (available >= 4000) statusBytes.back() = 0x4b;
  if (!scanning && reuse == 0) {
    ++publications;
    if (!compareWaveforms) std::copy(statusBytes.begin(), statusBytes.end(), frame.begin());
  }
}
uint32_t fact(void*, uint8_t kind) {
  if (kind == XP_UI_READER_RENDER_TEXT_AA) return textAA;
  if (kind == XP_UI_READER_RENDER_COUNTER) return counter;
  if (kind == XP_UI_READER_RENDER_FREQUENCY) return 3;
  return 0;
}
ResourceCallbacks callbacks{nullptr,
                            query,
                            operation,
                            [](void*, XpEpubFontScan*) -> uint8_t {
                              scanning = true;
                              return 1;
                            },
                            [](void*, XpEpubFontScan*) { scanning = false; },
                            [](void*, XpEpubFontScan*) {},
                            [](void*, uint8_t*, uint32_t) {},
                            [](void*, void* source) -> uint8_t {
                              if (source) {
                                ++installs;
                                if (rejectedSource) {
                                  ++refusals;
                                  return 0;
                                }
                                ++accepted;
                                capture->resident = static_cast<XpDisplaySource*>(source);
                                framesAtInstall = capture->trace.size();
                                if (changedBeforePin) ++generation;
                              } else {
                                ++detaches;
                                capture->resident = nullptr;
                                if (changedBeforePin) assert(capture->trace.size() == framesAtInstall);
                              }
                              return 1;
                            },
                            [](void*, size_t* n) {
                              *n = frame.size();
                              return frame.data();
                            },
                            fact,
                            command,
                            [](void*, uint8_t severity, const uint8_t* bytes, size_t len) {
                              std::string_view message(reinterpret_cast<const char*>(bytes), len);
                              if (message.substr(0, 14) == "Band refusal: ") {
                                assert(severity == 0);
                                reasons.emplace_back(message.substr(14));
                              }
                            }};
}  // namespace
extern "C" uint8_t xp_native_render_target(XpPageTarget* out, XpUiPaint*) {
  *out = {};
  out->fonts = &fonts;
  out->glyphs = {band ? band : frame.data(),
                 static_cast<uint32_t>(band ? rows * stride : frame.size()),
                 792,
                 528,
                 99,
                 band ? static_cast<int>(row) : 0,
                 band ? static_cast<int>(rows) : 528,
                 {0, 0, 792, 528},
                 0,
                 static_cast<uint8_t>(plane),
                 0,
                 static_cast<uint8_t>(band != nullptr),
                 static_cast<uint8_t>(scanning)};
  return 1;
}
int main() {
  xp_font_registry_init(&fonts, &generation, nullptr);
  static XpAppResources resources{};
  resources.font_owner = &fontAddress;
  resources.buffer_allocate = allocate;
  resources.buffer_release = release;
  // Encoded empty page. Advancing status inputs provide different visible pixels on each call.
  const uint8_t empty[6]{};
  XpPageInfo info{};
  assert(xp_page_arena_size(empty, sizeof(empty), &info) == 0);
  std::vector<uint8_t> arena(info.arena_size);
  assert(xp_page_decode(empty, sizeof(empty), 37, arena.data(), arena.size(), &info) == 0);
  auto run = [&](bool resident, unsigned refuse, bool source) {
    assert(live.empty());
    requests.clear();
    reasons.clear();
    rejectAt = refuse;
    rejectedSource = source;
    allocations = refusals = installs = accepted = scanSamples = visibleSamples = clocks = batteries = notes = plane =
        row = rows = 0;
    detaches = publications = 0;
    PanelCapture panel;
    capture = &panel;
    if (compareWaveforms) {
      // Establish the previous red plane, then select either a warm or forced-resync turn.
      panel.operation(XP_DISPLAY_OP_DISPLAY, frame.data(), frame.size(), 2);
      if (coldPanel) panel.operation(XP_DISPLAY_OP_RESYNC, nullptr, 0, 0, 0, 0, 1);
      panel.trace.clear();
    }
    band = nullptr;
    scanning = false;
    frame.fill(255);
    auto* owner = xp_epub_test_render_resources_create();
    xp_epub_test_render_resources_run(owner, &callbacks, &resources, arena.data(), arena.size(), resident, 768);
    xp_epub_test_render_resources_destroy(owner);
    residentOperations = panel.residentOperations;
    assert(live.empty() && panel.trace.size() > (textAA ? 50u : 10u));
    printf(
        "resident=%u refusal=%u source=%u allocations=%u refused=%u installs=%u accepted=%u scan=%u visible=%u "
        "cs_frames=%zu\n",
        resident, refuse, source, allocations, refusals, installs, accepted, scanSamples, visibleSamples,
        panel.trace.size());
    fflush(stdout);
    // Prewarm samples once. Only one subsequent status may supply visible pixels.
    assert(scanSamples == 1 && publications == 1);
    const unsigned samples = 1 + visibleSamples + (referenceSecond ? 1 : 0);
    assert(clocks == samples && batteries == samples && notes == samples);
    assert(statusBytes.back() == 0x4b);
    return panel.trace;
  };
  const auto first = run(false, 0, false);
  referenceSecond = true;
  const auto golden = run(false, 0, false);
  referenceSecond = false;
  assert(first != golden);
  for (unsigned fail : {1u, 2u, 3u}) {
    auto result = run(true, fail, false);
    assert(refusals == 1 && installs == 0 && visibleSamples == 2 && result == golden);
    const char* expected[] = {"scratch-allocation", "status-target", "plan-allocation"};
    assert(reasons == std::vector<std::string>{expected[fail - 1]});
    assert(requests.at(0) == 7920);
    if (fail > 1) assert(requests.at(1) == 3 * 528);
    if (fail == 3) assert(requests.at(2) > 12000 && requests.at(2) < 13000);
  }
  auto result = run(true, 0, true);
  assert(refusals == 1 && installs == 1 && !accepted && visibleSamples == 2 && result == golden);
  assert(reasons == std::vector<std::string>{"source-install"});
  run(true, 0, false);
  assert(reasons.empty());
  assert(!refusals && accepted == 1 && detaches == 1 && visibleSamples == 1);
  changedBeforePin = true;
  assert(run(true, 0, false) == golden && accepted == 1 && detaches == 1 && visibleSamples == 2);
  assert(reasons == std::vector<std::string>{"font-generation"});
  changedBeforePin = false;
  compareWaveforms = true;
  for (bool cold : {false, true}) {
    for (bool aa : {false, true}) {
      for (unsigned due : {1u, 3u}) {
        coldPanel = cold;
        textAA = aa;
        counter = due;
        const auto buffered = run(false, 0, false);
        assert(!accepted && !residentOperations);
        assert(run(true, 0, false) == buffered);
        assert(accepted == 1 && detaches == 1 && residentOperations && reasons.empty());
        assert(run(true, 0, true) == buffered);
        assert(!accepted && !residentOperations && reasons == std::vector<std::string>{"source-install"});
      }
    }
  }
}
