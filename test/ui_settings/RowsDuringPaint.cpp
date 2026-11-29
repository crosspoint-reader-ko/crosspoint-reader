#include <GfxRenderer.h>
#include <I18nKeys.h>
#include <fontIds.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <xp_ui_settings.h>

#include <algorithm>
#include <array>
#include <atomic>
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <functional>
#include <mutex>
#include <semaphore>
#include <string>
#include <string_view>
#include <thread>
#include <utility>
#include <vector>
#ifndef FBF_TEST_HISTORICAL_ROWS
#include "activities/settings/SettingsRowsLock.h"
#endif

namespace {
enum class SettingAction : uint8_t { UiFont = XP_UI_SETTINGS_ACTION_UI_FONT };
enum class SettingType { ENUM, ACTION };
struct SettingInfo {
  StrId nameId;
  const char* value;
  SettingType type = SettingType::ENUM;
  static SettingInfo Action(StrId id, SettingAction) { return {id, ""}; }
};
struct SettingsUiRow {
  const char* label = nullptr;
  const char* subtitle = nullptr;
  const char* value = nullptr;
  int16_t actionValue = 0;
  bool opensPicker = false;
};
const struct {
  const char* get(StrId id) const { return id == StrId::STR_CLOCK ? "First" : "Second"; }
} I18N;
struct DictionaryEntry {};
struct DictionaryRegistry {
  static void discover(std::vector<DictionaryEntry>&) {}
};
struct {
  void refreshIfDirty() {}
  int& registry() { return unused; }
  int unused;
} sdFontSystem;
constexpr size_t EXTRA_ROWS_PER_SECTION = 6;
int sectionFor(const SettingInfo&) { return XP_UI_SETTINGS_SECTION_DISPLAY; }
bool showOnDevice(const SettingInfo&) { return true; }
uint8_t capabilities() { return 0; }

// Only the label mapping is a platform leaf. The row and footer come from the section owner.
#define tr(id) #id
struct MappedInputManager {
  struct Labels {
    const char* confirm;
  };
  Labels mapLabels(const char*, const char* confirm, const char*, const char*) const { return {confirm}; }
};

struct RenderLock {
  enum class Mode { Try };
  static inline std::mutex display;
  std::unique_lock<std::mutex> guard;
  RenderLock() : guard(display) {}
  explicit RenderLock(Mode) : guard(display, std::try_to_lock) {}
  bool ownsLock() const { return guard.owns_lock(); }
};
struct RustActivityAdapter {
  std::function<void()> paint;
  virtual bool buildRustScene(XpUiScene&) = 0;
  void render(RenderLock&&) {
    XpUiScene scene{};
    assert(buildRustScene(scene));
    paint();
  }
};
struct SettingsUiActivity : RustActivityAdapter {
  virtual const SettingsUiRow* rowAt(int) const = 0;
  virtual void prepareRows() = 0;
  bool buildRustScene(XpUiScene&) override {
    prepareRows();
    return true;
  }
  const char* text(uint32_t handle) const;
};
struct SettingsActivity : SettingsUiActivity {
  std::atomic<bool> entryReady{true};
  int section = XP_UI_SETTINGS_SECTION_DISPLAY;
  int renderer = 0;
  MappedInputManager mappedInput;
  int selectedIndex() const { return 0; }
  int listCount() const { return static_cast<int>(settings.size()); }
  MappedInputManager::Labels footerLabels() const;
  struct {
    bool processRender(int, const MappedInputManager&) const { return false; }
  } optionPopup;
  int generation = 0;
  bool checkBorrow = false;
  std::atomic<bool> borrowed{false};
  bool rowsNeedRebuild = false;
#ifndef FBF_TEST_HISTORICAL_ROWS
  SettingsRowsLock::State rowsState;
#endif
  std::vector<SettingInfo> settings;
  struct Values : std::vector<std::string> {
    SettingsActivity& owner;
    explicit Values(SettingsActivity& owner) : owner(owner) {}
    void assign(size_t count, const std::string& value) {
      if (owner.checkBorrow) assert(!owner.borrowed.load());
      std::vector<std::string>::assign(count, value);
    }
  } rowValues_{*this};
  std::vector<SettingsUiRow> rowItems_;
#ifndef FBF_TEST_HISTORICAL_ROWS
  bool buildRustScene(XpUiScene&) override;
#endif

  std::vector<SettingInfo> getSettingsList(int*, const std::vector<DictionaryEntry>*) const {
    std::vector<SettingInfo> rows{{StrId::STR_CLOCK, "Value one"},
                                  {StrId::STR_ABOUT, generation ? "Changed" : "Value two"}};
    for (int i = 0; i < generation; ++i) rows.push_back({StrId::STR_ABOUT, "New"});
    return rows;
  }
  void rebuildSettings();
  void rebuildRowItems();
  void render(RenderLock&&);
  const SettingsUiRow* rowAt(int i) const override;
  void prepareRows() override {
    for (size_t i = 0; i < settings.size(); ++i) {
      rowValues_[i] = settings[i].value;
      rowItems_[i].value = rowValues_[i].c_str();
    }
  }
};
#include "settings_rebuild_methods.inc"

#ifndef FBF_TEST_HISTORICAL_ROWS
void checkQueuedDraw() {
  static std::binary_semaphore queued{0}, resume{0}, attempted{0};
  SettingsRowsLock::State state;
  std::thread input;
  {
    SettingsRowsLock first(state, SettingsRowsLock::Owner::Render);
    input = std::thread([&] {
      onTaskDelay = [] {
        onTaskDelay = nullptr;
        queued.release();
        resume.acquire();
      };
      SettingsRowsLock edit(state, SettingsRowsLock::Owner::Input);
    });
    queued.acquire();
  }
  std::atomic<bool> drew{false};
  std::thread second([&] {
    onTaskDelay = [] {
      onTaskDelay = nullptr;
      attempted.release();
    };
    SettingsRowsLock draw(state, SettingsRowsLock::Owner::Render);
    drew = true;
    attempted.release();
  });
  attempted.acquire();
  assert(!drew);
  resume.release();
  input.join();
  second.join();
  assert(drew && attempted.try_acquire());
}
#endif
}  // namespace

void testRowsDuringPaint(GfxRenderer& renderer, HalDisplay& display) {
#ifndef FBF_TEST_HISTORICAL_ROWS
  checkQueuedDraw();
  // Keep every index valid in both generations while distinguishing their lengths and footer choices.
  SettingsActivity prepared;
  prepared.settings.push_back({StrId::STR_CLOCK, ""});
  prepared.rowItems_.resize(2);
  prepared.rowItems_.front().opensPicker = true;
  assert(prepared.rowAt(1) == &prepared.rowItems_[1]);
  assert(std::string_view(prepared.footerLabels().confirm) == "STR_SELECT");
#endif
  SettingsActivity activity;
  activity.checkBorrow = std::getenv("FBF_TEST_ROW_BORROW") != nullptr;
  struct Frame {
    SettingsActivity& activity;
    GfxRenderer& renderer;
    bool changeRows = false;
    std::thread writer;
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
                      const char* value = f.activity.checkBorrow ? f.activity.text(c->resource) : nullptr;
                      f.activity.borrowed = value != nullptr;
                      f.writer = std::thread([&f] {
                        for (int generation : {1, 2}) {
                          f.activity.generation = generation;
                          f.activity.rebuildSettings();
                          assert(f.activity.settings.size() == static_cast<size_t>(2 + generation));
                        }
                      });
                      f.writer.join();
                      if (value) assert(std::string_view(value) == "Value one");
                      f.activity.borrowed = false;
                    }
                  }};
  activity.rebuildSettings();
  activity.prepareRows();
  assert(renderer.drawUiScene(scene, &paint));
  const auto expected = display.pixels;

  frame.changeRows = true;
  activity.paint = [&] {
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
  };
  activity.render(RenderLock{});
  XpUiScene next{};
  assert(activity.buildRustScene(next));
  assert(std::string_view(activity.text(7)) == "Changed");
  assert(renderer.drawUiScene(scene, &paint) && display.pixels != expected);
}
