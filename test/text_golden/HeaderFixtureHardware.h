#pragma once

struct Clock {
  uint32_t samples = 0;
  static inline uint32_t tick;
  XpHalClock state{};
  void reset() {
    const XpHalCalendar before{2026, 1, 1, 12, 34, 55};
    state = {xp_hal_clock_epoch(&before), 1000, true, true};
    samples = 0;
    tick = 10999;
  }
  bool isAvailable() const { return true; }
  bool formatTime(char* out, size_t len, bool twelve) {
    ++samples;
    const XpHalClockServices services{nullptr,
                                      [](void*, XpHalCalendar* date) {
                                        *date = {2026, 1, 1, 12, 35, 5};
                                        return true;
                                      },
                                      [] { return tick++; }};
    int64_t utc;
    assert(xp_hal_clock_read(&state, &services, &utc));
    return xp_hal_clock_format(out, len, twelve, utc / 3600 % 24, utc / 60 % 60);
  }
} halClock;

struct {
  unsigned samples = 0;
  unsigned getBatteryPercentage() {
    ++samples;
    return 63;
  }
} powerManager;
struct {
  unsigned samples = 0;
  bool isUsbConnected() {
    ++samples;
    return true;
  }
  bool touch = false;
  bool hasTouch() const { return touch; }
} gpio;
struct CrossPointSettings {
  enum class HIDE_BATTERY_PERCENTAGE { HIDE_ALWAYS, SHOW };
  static constexpr unsigned CLOCK_DST_MODE_COUNT = 3;
};
struct {
  bool clockShowInHeader = true, clockHasBeenSynced = true;
  uint8_t clockFormat = 0, clockDst = 0;
  CrossPointSettings::HIDE_BATTERY_PERCENTAGE hideBatteryPercentage = CrossPointSettings::HIDE_BATTERY_PERCENTAGE::SHOW;
} SETTINGS;
struct UITheme {
  static const UITheme& getInstance() {
    static UITheme theme;
    return theme;
  }
  static inline const ThemeMetrics* metrics = &BaseMetrics::values;
  const ThemeMetrics& getMetrics() const { return *metrics; }
};
const fui::ThemeTokens& refreshSharedUiThemeTokens(const fui::GfxRendererTarget&) {
  static const auto tokens = fui::themeTokensForLineHeight(20);
  return tokens;
}
