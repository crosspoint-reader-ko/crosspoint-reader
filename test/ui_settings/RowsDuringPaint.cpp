#include <GfxRenderer.h>
#include <fontIds.h>

#include <algorithm>
#include <array>
#include <cassert>
#include <cstdio>
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace {
struct SettingInfo {
  const char* nameId;
  const char* value;
};
struct SettingsUiRow {
  const char* label = nullptr;
  const char* subtitle = nullptr;
  const char* value = nullptr;
  int16_t actionValue = 0;
};
const struct {
  const char* get(const char* label) const { return label; }
} I18N;

struct SettingsUiActivity {
  virtual const SettingsUiRow* rowAt(int) const = 0;
  const char* text(uint32_t handle) const;
};
struct SettingsActivity : SettingsUiActivity {
  std::vector<SettingInfo> settings;
  std::vector<SettingsUiRow> rowItems_;
  std::vector<std::string> rowValues_;
  int generation = 0;
  struct ModelLock {
    explicit ModelLock(SettingsActivity&) {}
  };

  void buildSettings(std::vector<SettingInfo>& rows) {
    rows = {{"First", "Value one"}, {"Second", generation ? "Changed" : "Value two"}};
    for (int i = 0; i < generation; ++i) rows.push_back({"Another setting", "New"});
  }
  virtual void rebuildSettings() {
    buildSettings(settings);
    rebuildRowItems();
  }
  void rebuildRowItems();
  virtual std::span<const SettingInfo> inputSettings() const { return settings; }
  virtual int paintedRowCount() const { return static_cast<int>(settings.size()); }
  const SettingsUiRow* rowAt(int i) const override {
    return i >= 0 && static_cast<size_t>(i) < rowItems_.size() ? &rowItems_[i] : nullptr;
  }
  virtual void prepareRows() {
    for (size_t i = 0; i < settings.size(); ++i) {
      rowValues_[i] = settings[i].value;
      rowItems_[i].value = rowValues_[i].c_str();
    }
  }
};
#include "settings_rebuild_methods.inc"

class PinnedSettingsActivity final : public SettingsActivity {
  std::vector<SettingInfo> pending;
  std::span<const SettingInfo> choices;
  bool hasPending = false;

  std::span<const SettingInfo> inputSettings() const override { return choices; }
  int paintedRowCount() const override { return static_cast<int>(settings.size()); }

  void rebuildSettings() override {
    std::vector<SettingInfo> replacement;
    buildSettings(replacement);
    ModelLock lock(*this);
    pending.swap(replacement);
    choices = pending;
    hasPending = true;
  }

  void prepareRows() override {
    std::vector<SettingInfo> replacement;
    bool changed;
    {
      ModelLock lock(*this);
      changed = std::exchange(hasPending, false);
      if (changed) pending.swap(replacement);
    }
    if (changed) {
      // Moving vectors preserves the addresses in the loop's choices span.
      settings.swap(replacement);
      rebuildRowItems();
    }
    SettingsActivity::prepareRows();
  }

 public:
  using SettingsActivity::SettingsActivity;
};

#ifdef TEST_LIVE_SETTINGS_ROWS
using Section = SettingsActivity;
#else
using Section = PinnedSettingsActivity;
#endif
}  // namespace

void testRowsDuringPaint(GfxRenderer& renderer, HalDisplay& display) {
  Section owner;
  SettingsActivity& activity = owner;
  struct Frame {
    SettingsActivity& activity;
    GfxRenderer& renderer;
    bool changeRows = false;
  } frame{activity, renderer};
  XpUiCommand commands[3]{};
  commands[0].kind = XP_UI_CLEAR;
  for (int i = 1; i <= 2; ++i) {
    auto& c = commands[i];
    c.kind = XP_UI_TEXT_HANDLE;
    c.resource = i == 1 ? 3 : 7;
    c.generation = 1;
    c.font = UI_10_FONT_ID;
    c.rect = {20, static_cast<int16_t>(i * 50), 160, 35};
    c.max_lines = 1;
  }
  XpUiScene scene{commands, nullptr, nullptr, 1, 3, 0};
  XpUiPaint paint{&frame, nullptr, nullptr,
                  [](void* p, uint32_t id, uint32_t generation) -> uint8_t {
                    return generation == 1 && static_cast<Frame*>(p)->activity.text(id);
                  },
                  [](void* p, const XpGlyphTarget*, const XpUiCommand* c, XpUiRect clip) {
                    auto& f = *static_cast<Frame*>(p);
                    f.renderer.drawUiText(*c, clip, f.activity.text(c->resource));
                    if (c->resource == 3 && std::exchange(f.changeRows, false)) {
                      // Both input changes finish before the second row draws.
                      for (int generation : {1, 2}) {
                        f.activity.generation = generation;
                        f.activity.rebuildSettings();
                        assert(f.activity.inputSettings().size() == static_cast<size_t>(2 + generation));
                      }
                    }
                  }};
  activity.rebuildSettings();
  activity.prepareRows();
  assert(renderer.drawUiScene(scene, &paint));
  const auto expected = display.pixels;

  frame.changeRows = true;
  assert(renderer.drawUiScene(scene, &paint));
  size_t differences = 0;
  for (size_t i = 0; i < expected.size(); ++i) differences += display.pixels[i] != expected[i];
  if (differences) std::fprintf(stderr, "Rebuild changed %zu bytes of the active settings frame\n", differences);
  assert(differences == 0);
  const char* borrowed = activity.text(7);
  assert(borrowed && std::string_view(borrowed) == "Value two");
  assert(renderer.drawUiScene(scene, &paint) && display.pixels == expected);
  constexpr int stride = HalDisplay::DISPLAY_WIDTH_BYTES;
  std::array<uint8_t, 17 * stride> band{};
  XpPageTarget page{};
  renderer.pageTarget(page);
  auto& target = page.glyphs;
  target.buffer = band.data();
  target.strip = 1;
  for (int y = 0; y < target.height; y += 17) {
    target.originY = y;
    target.rows = std::min(17, target.height - y);
    target.bufferLen = target.rows * stride;
    band.fill(0x5a);
    assert(renderer.drawUiScene(scene, target, &paint));
    assert(std::equal(band.begin(), band.begin() + target.bufferLen, expected.begin() + y * stride));
  }
  activity.prepareRows();
  assert(std::string_view(activity.text(7)) == "Changed");
  assert(renderer.drawUiScene(scene, &paint) && display.pixels != expected);
}
