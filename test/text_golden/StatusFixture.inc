#include "status_spec.inc"
struct Rect {
  int x, y, width, height;
};
struct ThemeMetrics {
  int batteryWidth = 15, batteryHeight = 12, statusBarHorizontalMargin = 5, statusBarVerticalMargin = 19,
      progressBarMarginTop = 1, buttonHintsHeight = 40;
};
struct UITheme {
  ThemeMetrics metrics;
  static UITheme& getInstance() {
    static UITheme singleton;
    return singleton;
  }
  const ThemeMetrics& getMetrics() const { return metrics; }
  int getStatusBarHeight();
  int getProgressBarHeight();
};
struct {
  bool charging = false;
  unsigned samples = 0;
  bool isUsbConnected() {
    ++samples;
    return charging;
  }
} gpio;
struct StatusGauge {
  uint16_t percent = 57;
  unsigned samples = 0;
  bool change = false;
  XpHalBattery cache{};
  bool useGauge = false, gaugeOk = true;
  unsigned checkedReads = 0;
  static inline uint32_t now = 0;
  uint16_t getBatteryPercentage() {
    if (!useGauge) return (++samples == 2 && change) ? 100 : percent;
    const XpHalBatteryServices services{this, [] { return now; },
                                        [](void* ctx, uint16_t* out) {
                                          auto& gauge = *static_cast<StatusGauge*>(ctx);
                                          ++gauge.checkedReads;
                                          *out = gauge.percent;
                                          return gauge.gaugeOk;
                                        },
                                        [](void*) -> uint16_t { std::abort(); }};
    return xp_hal_power_battery(&cache, &services, true);
  }
  bool cachedGaugePercentage(uint16_t& out) const { return xp_hal_power_cached_gauge(&cache, now, &out); }
} powerManager;
struct {
  bool available = true, valid = true;
  unsigned samples = 0;
  bool isAvailable() const { return available; }
  bool formatTime(char* out, size_t n, bool twelve, bool = false) {
    ++samples;
    if (valid) snprintf(out, n, "%s", twelve ? "9:41 PM" : "21:41");
    return valid;
  }
} halClock;
struct BaseTheme {
  static constexpr int batteryPercentSpacing = 4;
  virtual ~BaseTheme() = default;
  virtual uint8_t batteryFillStyle() const { return 0; }
  static void drawBatteryOutline(const GfxRenderer&, int, int, int, int);
  static void drawBatteryLightningBolt(const GfxRenderer&, int, int);
  virtual void fillBatteryIcon(const GfxRenderer&, Rect, uint16_t) const;
  static void paintBatteryFill(const GfxRenderer&, Rect, uint16_t, bool, uint8_t);
  static Rect drawBatteryLabelAndOutline(const GfxRenderer&, Rect, bool, uint16_t);
  void drawBatteryLeft(const GfxRenderer&, Rect, bool) const;
  static void drawStatusBar(GfxRenderer&, float, int, int, std::string, int, int, bool, bool, bool);
};
struct LyraTheme : BaseTheme {
  uint8_t batteryFillStyle() const override { return 1; }
  void fillBatteryIcon(const GfxRenderer&, Rect, uint16_t) const override;
};
static BaseTheme classic;
static LyraTheme lyra;
static BaseTheme* active = &classic;
#define GUI (*active)
static GfxRenderer* target;
#ifdef PREVIEW_RUSSIAN_TITLE
static const char* localizedPreview(const char* key) {
  return std::getenv("FBF_RUSSIAN_PREVIEW") && !strcmp(key, "STR_EXAMPLE_BOOK") ? "Название книги" : key;
}
#define tr(id) localizedPreview(#id)
#else
#define tr(id) #id
#endif
#include "status_native.inc"
