#include <Arduino.h>
#include <BlePageTurner.h>
#include <BoardConfig.h>
#include <Epub.h>
#include <FontCacheManager.h>
#include <GfxRenderer.h>
#include <HalClock.h>
#include <HalDisplay.h>
#include <HalFrontlight.h>
#include <HalGPIO.h>
#include <HalMemory.h>
#include <HalPowerManager.h>
#include <HalStorage.h>
#include <HalSystem.h>
#include <HalTiltSensor.h>
#include <I18n.h>
#include <Logging.h>
#include <SPI.h>
#include <TrustedTime.h>
#include <VectorFontSupport.h>
#include <WiFi.h>
#include <XteinkDetect.h>
#include <ZipFile.h>
#include <builtinFonts/pretendard_10_regular.h>
#include <esp_heap_caps.h>
#include <esp_wifi.h>
#include <miniz.h>
#include <time.h>
#include <xp_ffi.h>

#include <atomic>
#include <cstdarg>
#include <cstring>

#include "CrossPointSettings.h"
#include "CrossPointState.h"
#include "KOReaderCredentialStore.h"
#include "LcpPassphraseStore.h"
#include "MappedInputManager.h"
#include "OpdsServerStore.h"
#include "OpdsTokenStore.h"
#include "RecentBooksStore.h"
#include "SdCardFontSystem.h"
#include "WifiCredentialStore.h"
#include "activities/Activity.h"
#include "activities/ActivityManager.h"
#include "activities/settings/SdFirmwareUpdateActivity.h"
#include "components/HeaderBackTapTarget.h"
#include "components/UITheme.h"
#include "components/UiAppHelpers.h"
#include "fontIds.h"
#include "platform/UsbSerialJtagHandoff.h"
#include "util/ButtonNavigator.h"
#include "util/PluginEvents.h"
#include "util/ScreenshotUtil.h"
#include "util/SlideSwitch.h"
#include "util/Timezones.h"

#if CROSSPOINT_VECTOR_FONTS
// Rendering (incl. FreeType TTF rasterization) runs on the Arduino loop task.
// The default 8 KB stack overflows inside FreeType's FT_Open_Face / variable-font
// parsing. This runtime override applies even with the prebuilt (dio_opi) core,
// where CONFIG_ARDUINO_LOOP_STACK_SIZE from sdkconfig is baked in and ignored.
// Vector-font boards only: without TTF the stock loop stack has always sufficed,
// and non-PSRAM boards need the 16KB back in DRAM.
SET_LOOP_TASK_STACK_SIZE(24 * 1024)
#endif

GfxRenderer renderer(display);
MappedInputManager mappedInputManager(gpio, renderer);
ActivityManager activityManager(renderer, mappedInputManager);
SdCardFontSystem sdFontSystem;
FontCacheManager fontCacheManager(renderer.getFontMap());
// Debug builds stay awake while a USB host is attached, so the serial port survives.
// Add -DCROSSPOINT_USB_STAY_AWAKE for a local rc build; released builds never set it.
#if (LOG_LEVEL >= 2 || defined(CROSSPOINT_USB_STAY_AWAKE)) && ARDUINO_USB_MODE && ARDUINO_USB_CDC_ON_BOOT
#define USB_HOST_KEEPS_AWAKE 1
#endif

static unsigned long allowSleepAt = 0;
// A wake hold must never become an in-app power-button action.  Boot may continue
// while the button is held; swallow the one release that ends that wake gesture.
static bool wakePowerReleasePending = false;

// Fonts: the Korean build ships one built-in font, Pretendard 10pt (full Hangul and Hanja),
// for the UI and as the default reader font. Larger reader sizes come from SD-card fonts.
EpdFont pretendard10RegularFont(&pretendard_10_regular);
EpdFontFamily pretendardFontFamily(10, &pretendard10RegularFont);

// Definitions for SilentRestart.h. RTC_NOINIT survives ESP.restart() but not power loss.
RTC_NOINIT_ATTR uint32_t silentRebootMagic;
RTC_NOINIT_ATTR uint32_t silentRebootTarget;
RTC_NOINIT_ATTR uint32_t silentRebootPayload;
constexpr uint32_t SILENT_REBOOT_MAGIC = 0xC1EAB007;
constexpr uint32_t SILENT_REBOOT_TARGET_HOME = 0;
constexpr uint32_t SILENT_REBOOT_TARGET_READER = 1;
constexpr uint32_t SILENT_REBOOT_TARGET_SETTINGS = 2;
constexpr uint32_t SILENT_REBOOT_TARGET_JOIN_NETWORK = 3;
constexpr uint32_t SILENT_REBOOT_TARGET_MAX = SILENT_REBOOT_TARGET_JOIN_NETWORK;
constexpr uint32_t SILENT_REBOOT_LIGHT_ON = 1U << 0;

// How the device is coming back to life, resolved once at boot. Both resume
// flows suppress the splash and leave the panel holding its pre-boot frame; a
// plain boot shows the splash. See setup() for the resolution.
enum class BootResume : uint8_t {
  Splash,          // cold boot, flash, panic, or plain reboot
  Silent,          // heap-defrag ESP.restart() (RTC flag; lost on power loss)
  SplashlessWake,  // wake from deep sleep with the splash suppressed by the SD flag
};

// Latched true once enterDeepSleep() commits to sleeping, before it tears down
// the current activity. WiFi activities call silentRestart() in onExit() to
// clear heap fragmentation on the way out, but deep sleep is a full chip reset
// on wake and already clears the heap, so rebooting here would just power the
// device back up against the user's sleep gesture. Never cleared:
// startDeepSleep() does not return, so a set latch only ends at the wakeup reset.
static bool deepSleepInProgress = false;

// A silent restart is internal maintenance, so the light must come back exactly
// as the user left it. SETTINGS.frontlightOn is the saved preference and
// legitimately diverges from the live state (a wake with Restore Light on Wake
// off leaves the light off while the saved "was on" preference is kept), so
// carry the live state across the reboot instead of re-deriving it from
// settings. Cleared with the magic in setup().
static void armSilentReboot(const uint32_t target) {
  silentRebootTarget = target;
  silentRebootPayload = Frontlight.isOn() ? SILENT_REBOOT_LIGHT_ON : 0;
  silentRebootMagic = SILENT_REBOOT_MAGIC;
}

static void applySlideSwitchAtWake() {
  if (!gpio.hasToggleSwitch()) return;
  const bool on = gpio.isToggleSwitchOn();
  switch (SETTINGS.slideSwitchAction) {
    case CrossPointSettings::SLIDE_SWITCH_NIGHT_MODE:
      if ((SETTINGS.screenInverted != 0) == on) return;
      SETTINGS.screenInverted = on;
      break;
    case CrossPointSettings::SLIDE_SWITCH_TOUCH_CONTROLS:
      if ((SETTINGS.touchReaderControls != CrossPointSettings::TOUCH_READER_OFF) == on) return;
      SETTINGS.touchReaderControls = on ? CrossPointSettings::TOUCH_READER_ON : CrossPointSettings::TOUCH_READER_OFF;
      break;
    default:
      if (!Frontlight.present() || (Frontlight.isOn() == on && (SETTINGS.frontlightOn != 0) == on)) return;
      Frontlight.setOn(on);
      SETTINGS.frontlightOn = on;
      break;
  }
  SETTINGS.saveToFile();
}

// Returns instead of rebooting when sleep supersedes the reboot; callers keep
// running in that case.
static bool prepareSilentRestartTo(const uint32_t target, const char* targetName) {
  if (deepSleepInProgress) return false;  // sleeping supersedes the heap-defrag reboot
  armSilentReboot(target);
  LOG_DBG("MAIN", "Silent restart (target=%s)", targetName);
  return true;
}

bool prepareSilentRestartToReader() { return prepareSilentRestartTo(SILENT_REBOOT_TARGET_READER, "reader"); }

void finishSilentRestart() {
  delay(50);
  ESP.restart();
}

static void silentRestartTo(const uint32_t target, const char* targetName) {
  if (!prepareSilentRestartTo(target, targetName)) return;
  // E-ink retains the previous frame until the target's first paint lands
  // (~2-3s). Without an overlay, users don't see the reboot and fire input
  // through to the new activity. On Home, Select on the default
  // selectorIndex=0 opens the most-recent book, looking like a trampoline back
  // to the reader they just exited.
  GUI.drawPopup(renderer, tr(STR_LOADING_POPUP));
  finishSilentRestart();
}

void silentRestart() { silentRestartTo(SILENT_REBOOT_TARGET_HOME, "home"); }

void silentRestartToReader() { silentRestartTo(SILENT_REBOOT_TARGET_READER, "reader"); }

void silentRestartToSettings() { silentRestartTo(SILENT_REBOOT_TARGET_SETTINGS, "settings"); }

void silentRestartToJoinNetwork() {
  if (deepSleepInProgress) return;
#if FREEINK_CAP_TOUCH
  // A software reset would cycle touch/frontlight rails; those boards proceed
  // into Join Network without the fresh-heap reboot (return, don't stop WiFi —
  // this runs on the way *in*, unlike the exit-time silentRestart()).
  if (BoardConfig::hasTouch()) return;
#endif
  armSilentReboot(SILENT_REBOOT_TARGET_JOIN_NETWORK);
  LOG_DBG("MAIN", "Silent restart (target=join-network)");
  GUI.drawPopup(renderer, tr(STR_LOADING_POPUP));
  delay(50);
  ESP.restart();
}

void restartToHomeAfterStorageHandoff() {
  if (deepSleepInProgress) return;  // sleeping supersedes the storage handoff reboot
  armSilentReboot(SILENT_REBOOT_TARGET_HOME);
  LOG_DBG("MAIN", "Restart after storage handoff (target=home)");
  GUI.drawPopup(renderer, tr(STR_LOADING_POPUP));
  delay(50);
  handoffUsbOtgToSerialJtag();
  ESP.restart();
}

// BLE physical host callbacks: heap, file transfer, speed and logging. Rust drives the tick and
// screen admission; the native sleep path still calls beforeSleep.
namespace pageturner {
std::atomic<bool> holdsCpu{false};

bleturner::Heap heap() {
  const auto h = HalMemory::getInternalHeap();
  return {h.freeBytes, h.largestBlockBytes};
}

bool yieldForRadio() { return true; }        // the reader keeps no parser alive between pages
bool fileTransferActive() { return false; }  // file transfer is a screen of its own: the radio is off there

// Publish the shared CPU hold; Rust then applies the existing HAL clock policy.
void holdFullSpeed(const bool hold) { holdsCpu.store(hold); }

void log(const bool error, const char* format, va_list args) {
#ifdef ENABLE_SERIAL_LOG
  if (!error && LOG_LEVEL < 1) return;
  char line[160];
  vsnprintf(line, sizeof(line), format, args);
  logPrintf(error ? "ERR" : "INF", "BLE", "%s", line);
#else
  (void)error;
  (void)format;
  (void)args;
#endif
}

const bleturner::Host host{heap, yieldForRadio, fileTransferActive, holdFullSpeed, log, nullptr};
}  // namespace pageturner

constexpr char SLEEP_FRAME_FILE[] = "/.crosspoint/sleep_frame.bin";

static void saveSleepFrameBuffer() {
  HalFile file;
  if (!Storage.openFileForWrite("SLP", SLEEP_FRAME_FILE, file)) return;
  file.write(renderer.getFrameBuffer(), renderer.getBufferSize());
  file.close();
}

static bool loadSleepFrameBuffer() {
  HalFile file;
  if (!Storage.openFileForRead("SLP", SLEEP_FRAME_FILE, file)) return false;
  const size_t bufferSize = display.getBufferSize();
  const size_t bytesRead = file.read(display.getFrameBuffer(), bufferSize);
  file.close();
  if (bytesRead != bufferSize) {
    Storage.remove(SLEEP_FRAME_FILE);
    return false;
  }
  Storage.remove(SLEEP_FRAME_FILE);
  return true;
}

// Plugin-event delivery on the way into deep sleep. sleep.enter is delivered
// now — over the live connection, or by bringing WiFi up when a plugin
// subscribes (e.g. fetching a fresh /sleep.bmp so THIS sleep shows it — the
// drain runs before goToSleep() renders the sleep screen). The connect path
// is bounded (join deadline + drain event budget), skipped on low battery,
// and sleep is never blocked on the network: a failed join or delivery just
// sleeps with the previous image and the queued events retry on the next
// drain (at-least-once). The caller's WiFi shutdown tears the radio down
// either way. Deferrable events already queued (reader.exit) ride along in
// the same drain.
// Release event delivery's stack before drawing the sleep screen.
[[gnu::noinline]] static void deliverSleepPluginEvents(const bool allowNetwork) {
  // Activity-owned state must be queued before sleep.enter and before this
  // same-sleep drain. The hook is idempotent with ordinary activity teardown.
  activityManager.prepareForSleep();

  // Sleeping straight out of a book is the common flow, but the reader's own
  // reader.exit only fires later, inside goToSleep() — after this drain. Carry
  // the book and progress on sleep.enter itself so a sync handler bound to it
  // pushes current progress on THIS connection, not the next one.
  pluginevents::Var vars[3];
  size_t varCount = 0;
  char percent[8], endPercent[8];
  const ScreenshotInfo info = activityManager.getScreenshotInfo();
  if (info.readerType != ScreenshotInfo::ReaderType::None && !APP_STATE.openEpubPath.empty()) {
    snprintf(percent, sizeof(percent), "%d", info.progressPercent);
    vars[varCount++] = {"book", APP_STATE.openEpubPath.c_str()};
    vars[varCount++] = {"percent", percent};
    snprintf(endPercent, sizeof(endPercent), "%d", info.endProgressPercent);
    vars[varCount++] = {"end_percent", endPercent};
  }
  pluginevents::emit(pluginevents::Event::SleepEnter, vars, varCount);
  if (!allowNetwork) return;
  if (WiFi.status() == WL_CONNECTED) {
    pluginevents::drain(&renderer);
    return;
  }
  // Any connect-flagged queued event justifies the join, not only
  // sleep.enter: reader.session is queued while reading and delivered on this
  // same sleep, and a progress-sync plugin usually subscribes to it alone.
  if (!pluginevents::wantsConnectAny()) return;
  if (powerManager.getBatteryPercentage() < 20) return;
  // Sleep can be the first WiFi use since boot or deep-sleep wake.
  WIFI_STORE.loadFromFile();
  const auto cred = WIFI_STORE.findCredential(WIFI_STORE.getLastConnectedSsid());
  if (!cred) return;

  GUI.drawPopup(renderer, tr(STR_LOADING_POPUP));
  WiFi.mode(WIFI_STA);
  WiFi.begin(cred->ssid.c_str(), cred->password.c_str());
  const unsigned long joinDeadline = millis() + 10000;
  while (WiFi.status() != WL_CONNECTED && millis() < joinDeadline) {
    delay(100);
  }
  if (WiFi.status() == WL_CONNECTED) {
    trustedtime::startSync();  // snap the clock floor while the network is up
    pluginevents::drain(&renderer);
  } else {
    LOG_DBG("MAIN", "Sleep-event WiFi join timed out; deferring delivery");
  }
}

#if FREEINK_DEVICE_PICCO
// Charge strip along the bottom of the retained sleep screen.
static void drawSleepChargeStrip(const bool charging, const uint16_t percent) {
  RenderLock lock;
  const int h = renderer.getLineHeight(SMALL_FONT_ID) + 12;
  const int y = renderer.getScreenHeight() - h;
  renderer.fillRect(0, y, renderer.getScreenWidth(), h, false);
  char text[48];
  snprintf(text, sizeof(text), "%s  %u%%", charging ? tr(STR_CHARGING) : tr(STR_CHARGED), percent);
  renderer.drawCenteredText(SMALL_FONT_ID, y + 6, text);
  renderer.displayBuffer(HalDisplay::FAST_REFRESH);
}

// Shows the charge strip while the power HAL holds sleep on USB power, and
// removes it again if USB goes away. Returns true when the power button ended
// the hold.
static bool holdSleepWhileUsbPowered() {
  if (!gpio.isUsbConnected()) return false;
  // Keep the sleep frame so unplugging can remove the strip. 48 KB of PSRAM,
  // freed when the hold ends.
  const size_t frameSize = renderer.getBufferSize();
  auto* const sleepFrame = static_cast<uint8_t*>(heap_caps_malloc(frameSize, MALLOC_CAP_SPIRAM));
  if (sleepFrame) memcpy(sleepFrame, renderer.getFrameBuffer(), frameSize);
  const bool buttonPressed = powerManager.holdWhileUsbPowered(gpio, drawSleepChargeStrip);
  if (sleepFrame) {
    if (!buttonPressed) {
      RenderLock lock;
      memcpy(renderer.getFrameBuffer(), sleepFrame, frameSize);
      renderer.displayBuffer(HalDisplay::FAST_REFRESH);
    }
    heap_caps_free(sleepFrame);
  }
  return buttonPressed;
}
#endif

// Enter deep sleep mode
void enterDeepSleep(bool fromTimeout = false) {
  HalPowerManager::Lock powerLock;  // Ensure we are at normal CPU frequency for sleep preparation
  APP_STATE.lastSleepFromReader = activityManager.isReaderActivity();

  // Sleep may end in a power-off (battery death, latch); persist the clock
  // floor now so a later cold boot resumes from it.
  trustedtime::note();

  // Stop Bluetooth before plugin delivery can start WiFi; a timeout defers delivery.
  deepSleepInProgress = true;
  const bool bluetoothStopped = bleturner::beforeSleep(2000);
  if (!bluetoothStopped) LOG_ERR("SLP", "Bluetooth did not stop; deferring sleep-event delivery");
  deliverSleepPluginEvents(bluetoothStopped);

  const bool isQuickResumeSleep =
      SETTINGS.sleepScreen == CrossPointSettings::SLEEP_SCREEN_MODE::QUICK_RESUME ||
      (fromTimeout &&
       SETTINGS.quickResumeSleepScreen == CrossPointSettings::QUICK_RESUME_SLEEP_SCREEN::QUICK_RESUME_AFTER_TIMEOUT);
  // Every sleep mode leaves a complete retained frame on the e-ink panel. Keep
  // it visible until the first useful reader or home paint replaces it.
  APP_STATE.showBootScreen = false;

  APP_STATE.saveToFile();

  activityManager.goToSleep(fromTimeout);

  if (isQuickResumeSleep) {
    saveSleepFrameBuffer();
  } else if (Storage.exists(SLEEP_FRAME_FILE)) {
    // A stale Quick Resume frame must not replace the selected sleep screen during wake.
    Storage.remove(SLEEP_FRAME_FILE);
  }

  // Tear down WiFi so the modem power domain isn't held alive across deep sleep.
  // Wake from deep sleep is effectively a chip reset, so no state needs to survive.
  if (WiFi.getMode() != WIFI_MODE_NULL) {
    WiFi.disconnect(true);
    WiFi.mode(WIFI_OFF);
  }

#if FREEINK_DEVICE_PICCO
  // The I2C LED driver keeps its state through deep sleep; switch it off here
  // (SETTINGS.frontlightOn keeps the preference for restore-on-wake).
  Frontlight.setOn(false);
  const bool wakeOnHeldButton = holdSleepWhileUsbPowered();
#else
  const bool wakeOnHeldButton = false;
#endif

  halTiltSensor.deepSleep();
  display.deepSleep();
  Storage.prepareForDeepSleep();
  LOG_DBG("MAIN", "Entering deep sleep");
  drainLogs();

  powerManager.startDeepSleep(gpio, wakeOnHeldButton);
}

namespace {
void mappedSnapshot(uint8_t physical, uint8_t fullButtons, uint8_t consumeRelease, uint8_t homeAction,
                    XpAppMappedSnapshot* snapshot) {
  const auto home = static_cast<HomeButtonAction>(homeAction);
  *snapshot = {};
  auto& input = snapshot->input;
  if (fullButtons) {
    constexpr MappedInputManager::Button buttons[] = {
        MappedInputManager::Button::Back,        MappedInputManager::Button::Confirm,
        MappedInputManager::Button::NavNext,     MappedInputManager::Button::NavPrevious,
        MappedInputManager::Button::Left,        MappedInputManager::Button::Right,
        MappedInputManager::Button::Up,          MappedInputManager::Button::Down,
        MappedInputManager::Button::Power,       MappedInputManager::Button::PageBack,
        MappedInputManager::Button::PageForward, MappedInputManager::Button::ScreenLeft,
        MappedInputManager::Button::ScreenRight, MappedInputManager::Button::ScreenUp,
        MappedInputManager::Button::ScreenDown};
    for (unsigned i = 0; i < sizeof(buttons) / sizeof(buttons[0]); ++i) {
      if (mappedInputManager.wasPressed(buttons[i], home)) input.pressed |= 1u << i;
      if (mappedInputManager.wasReleased(buttons[i], home)) input.released |= 1u << i;
      if (mappedInputManager.isPressed(buttons[i])) input.held |= 1u << i;
    }
    input.now_ms = millis();
    input.held_ms = mappedInputManager.getHeldTime(home);
    const auto touch = touchSnapshotFrom(mappedInputManager);
    input.touch_x = touch.touchX;
    input.touch_y = touch.touchY;
    input.touch_flags = (touch.touchPressed ? XP_UI_TOUCH_PRESSED : 0) |
                        (touch.touchReleased ? XP_UI_TOUCH_RELEASED : 0) | (touch.touchHeld ? XP_UI_TOUCH_HELD : 0);
  }
  const bool homeKeys = !physical && !consumeRelease;
  if (fullButtons || homeKeys) {
    switch (mappedInputManager.wasSwipe()) {
      case MappedInputManager::SwipeDir::Up:
        input.swipe = XP_UI_SWIPE_UP;
        break;
      case MappedInputManager::SwipeDir::Down:
        input.swipe = XP_UI_SWIPE_DOWN;
        break;
      case MappedInputManager::SwipeDir::Left:
        input.swipe = XP_UI_SWIPE_LEFT;
        break;
      case MappedInputManager::SwipeDir::Right:
        input.swipe = XP_UI_SWIPE_RIGHT;
        break;
      case MappedInputManager::SwipeDir::None:
        break;
    }
  }
  if (homeKeys) {
    input.now_ms = millis();
    snapshot->home_key_pressed = gpio.wasHomeKeyPressed();
    snapshot->home_key_tapped = gpio.wasHomeKeyTapped();
    snapshot->home_key_long_pressed = gpio.wasHomeKeyLongPressed();
    snapshot->has_home_key = gpio.hasHomeKey();
  }
  if (physical || homeKeys) snapshot->power_released = gpio.wasReleased(HalGPIO::BTN_POWER);
  if (physical) {
    if (!fullButtons && mappedInputManager.wasReleased(MappedInputManager::Button::Power, home))
      input.released |= XP_UI_POWER;
    snapshot->power_held_ms = gpio.getPowerButtonHeldTime();
    snapshot->power_held = gpio.isPressed(HalGPIO::BTN_POWER);
    snapshot->physical_down = gpio.isPressed(HalGPIO::BTN_DOWN);
    snapshot->any_pressed = gpio.wasAnyPressed();
    snapshot->any_released = gpio.wasAnyReleased();
    snapshot->touch_activity = gpio.wasTouchActivity();
#if USB_HOST_KEEPS_AWAKE
    snapshot->touch_activity |= logSerial.isPlugged();
#endif
    snapshot->has_switch = gpio.hasToggleSwitch();
    snapshot->switch_on = gpio.isToggleSwitchOn();
    snapshot->usb_changed = gpio.wasUsbStateChanged();
  }
  if (consumeRelease) {
    snapshot->suppressed_release = mappedInputManager.consumeSuppressedRelease();
    snapshot->home_gesture = mappedInputManager.wasHomeGesture(home);
    snapshot->light_panel_gesture = mappedInputManager.wasLightPanelGesture();
    int tx = 0, ty = 0;
    snapshot->status_bar_tap = mappedInputManager.hasTouch() && mappedInputManager.wasScreenTapped(tx, ty) && ty < 44 &&
                               !HeaderBackTapTarget::contains(tx, ty);
  }
  snapshot->cpu_hold = pageturner::holdsCpu.load();
}

const XpAppRuntime& appRuntime() {
  static const XpAppRuntime runtime{
      .input_mapped_query = mappedSnapshot,
      .input_poll = [](uint8_t phase, uint8_t sharedPower) -> XpHalInputPoll {
        switch (static_cast<XpAppInputPhase>(phase)) {
          case XP_APP_INPUT_POLL:
            gpio.setSharedConfirmPowerShortPressEmitsPower(sharedPower != 0);
            return mappedInputManager.pollRaw();
          case XP_APP_INPUT_FEEDBACK:
            mappedInputManager.pollFeedback();
            break;
          case XP_APP_INPUT_FINISH:
            mappedInputManager.pollFinish();
            break;
        }
        return {};
      },
      .input_power_confirm =
          [](uint8_t clicked) {
#if FREEINK_CAP_TOUCH
            mappedInputManager.setPowerConfirmClickFrame(clicked != 0);
#else
            (void)clicked;
#endif
          },
      .input_remote_click = [](uint8_t button) -> uint8_t {
        return mappedInputManager.injectRemoteClick(static_cast<RemoteButton>(button));
      },
      .loop_settings =
          [](XpAppSettings* settings) {
            *settings = {};
            const auto& stored = SETTINGS;
            settings->power_duration = stored.getPowerButtonDuration();
            settings->sleep_minutes = stored.sleepTimeoutMinutes;
            settings->idle_power_saving = HalPowerManager::IDLE_POWER_SAVING_MS;
            settings->home_tap = stored.homeButtonTapAction;
            settings->home_double = stored.homeButtonDoubleTapAction;
            settings->home_long = stored.homeButtonLongPressAction;
            settings->short_power = stored.shortPwrBtn;
            settings->double_power_light = stored.doubleClickPwrLight;
            settings->slide_action = stored.slideSwitchAction;
            settings->tilt = stored.tiltPageTurn;
            settings->reader_orientation = stored.orientation;
            settings->fading_fix = stored.fadingFix;
            settings->screen_inverted = stored.screenInverted;
            settings->touch_reader = stored.touchReaderControls;
            settings->frontlight_on = stored.frontlightOn;
            settings->is_x4pro = BoardConfig::isX4Pro();
            settings->is_papermono = FREEINK_DEVICE_PAPERMONO;
          },
      .display_geometry = []() -> XpAppDisplayGeometry {
        return {renderer.getScreenWidth(), renderer.getScreenHeight(), renderer.getOrientation(),
                static_cast<uint8_t>(renderer.hasFrameBuffer())};
      },
      .header_back_clear = [] { HeaderBackTapTarget::clear(); },
      .now_ms = []() -> uint32_t { return millis(); },
      .delay_ms = [](uint32_t ms) { delay(ms); },
      .raw_input_sample = [](XpHalRawInput* out) { *out = gpio.rawInputSample(); },
      .yield_task = [] { yield(); },
      .power_context = [](XpHalPowerContext* out) { *out = powerManager.context(); },
      .tilt_context = [](XpHalTiltContext* out) { *out = halTiltSensor.context(); },
      .battery_capacity_step = []() -> uint8_t { return BatteryMonitor::loadDesignCapacity(); },
      .fading_fix = [](uint8_t enabled) { renderer.setFadingFix(enabled); },
      .memory_diagnostic =
          [] {
            if (!(Serial || FREEINK_LOG_TRANSPORT == FREEINK_LOG_TRANSPORT_ROM_PRINTF)) return;
            const auto heap = HalMemory::getInternalHeap();
            LOG_INF("MEM", "Free: %zu bytes, Total: %zu bytes, Min Free: %zu bytes, MaxAlloc: %zu bytes",
                    heap.freeBytes, heap.totalBytes, heap.minFreeBytes, heap.largestBlockBytes);
#ifdef BOARD_HAS_PSRAM
            const auto psram = HalMemory::getPsramHeap();
            LOG_INF("MEM", "PSRAM: Free: %zu bytes, Total: %zu bytes, Min Free: %zu bytes, MaxAlloc: %zu bytes",
                    psram.freeBytes, psram.totalBytes, psram.minFreeBytes, psram.largestBlockBytes);
#endif
          },
      .console_service =
          [] {
            if (logSerial.available() <= 0) return;
            String line = logSerial.readStringUntil('\n');
            if (!line.startsWith("CMD:")) return;
            String command = line.substring(4);
            command.trim();
            if (command == "SCREENSHOT") {
              const uint32_t size = display.getBufferSize();
              logSerial.printf("SCREENSHOT_START:%d\n", size);
              logSerial.write(display.getFrameBuffer(), size);
              logSerial.printf("SCREENSHOT_END\n");
            }
          },
      .screenshot = [] { ScreenshotUtil::takeScreenshot(renderer); },
      .touch_feedback = [](uint8_t longPress) { haptic_feedback::touchAction(longPress != 0); },
      .frontlight_present = []() -> uint8_t { return Frontlight.present(); },
      .light_state = []() { return Frontlight.lightState(); },
      .light_output = [](uint8_t brightness) { Frontlight.writeOutput(brightness); },
      .settings_save =
          [](const XpAppSettings* settings) {
            SETTINGS.frontlightOn = settings->frontlight_on;
            SETTINGS.screenInverted = settings->screen_inverted;
            SETTINGS.touchReaderControls = settings->touch_reader;
            SETTINGS.saveToFile();
          },
      .wifi_active = []() -> uint8_t { return WiFi.getMode() != WIFI_MODE_NULL; },
      .ble_restart = [](uint8_t phase, uint8_t lightOn) -> uint8_t {
        switch (static_cast<XpAppBleRestartPhase>(phase)) {
          case XP_APP_BLE_RESTART_ALLOWED:
            return !deepSleepInProgress;
          case XP_APP_BLE_RESTART_ARM:
            silentRebootTarget = SILENT_REBOOT_TARGET_READER;
            silentRebootPayload = lightOn ? SILENT_REBOOT_LIGHT_ON : 0;
            silentRebootMagic = SILENT_REBOOT_MAGIC;
            LOG_DBG("MAIN", "Silent restart (target=reader)");
            return 1;
          case XP_APP_BLE_RESTART_EXECUTE:
            ESP.restart();
            return 1;
        }
        return 0;
      },
      .sleep_enter = [](uint8_t timeout) { enterDeepSleep(timeout != 0); },
      .diagnostic =
          [](uint8_t event, uint32_t first, uint32_t second) {
            switch (event) {
              case 0:
                LOG_DBG("ACT", "Entering activity: Home");
                break;
              case 1:
                LOG_DBG("ACT", "Exiting activity: Home");
                break;
              case 2:
                LOG_ERR("ACT", "OOM: Rust application resource %u", first);
                break;
              case 3:
                LOG_ERR("RUI", "Cannot build or paint Home scene");
                break;
              case 5:
                LOG_DBG("LOOP", "New max loop duration: %lu ms (activity: %lu ms)", static_cast<unsigned long>(first),
                        static_cast<unsigned long>(second));
                break;
              case 6:
                LOG_DBG("SLP", "Auto-sleep triggered after %lu ms of inactivity", static_cast<unsigned long>(first));
                break;
              case 7:
                LOG_DBG("MAIN", "Power button held %lums, sleeping", static_cast<unsigned long>(first));
                break;
              case 8:
                LOG_DBG("MAIN", "Manual screen refresh triggered");
                break;
              case 9:
                LOG_ERR("ACT", "Pop set but currentActivity is null; ignoring pop request");
                break;
              case 10:
                LOG_ERR("ACT", "Result transfer failed for kind=%u", first);
                break;
              case 11:
                LOG_INF("LIGHT", "Frontlight toggled %s", first ? "on" : "off");
                break;
              case 12:
                LOG_INF("SWITCH", "Slide switch %s", first ? "on" : "off");
                break;
              default:
                break;
            }
          },
  };
  return runtime;
}
}  // namespace

void setupDisplayAndFonts(bool seamless = false) {
#if !FREEINK_MCU_C3
  // C3 resolves its controller in HalGPIO::begin() before SPI claims the
  // display pins. X4 Pro skips that C3-only path, so probe here before
  // display.begin() selects and initializes its panel driver.
  static bool controllerResolved = false;
  if (!controllerResolved) {
    controllerResolved = true;
    if (freeink::applyXteinkDisplayController()) {
      LOG_DBG("MAIN", "Panel controller: UltraChip UC81xx variant detected");
    }
  }
#endif

  display.begin(seamless);
  renderer.begin();
  activityManager.begin(appRuntime());
  LOG_DBG("MAIN", "Display initialized");

  renderer.setFontCacheManager(&fontCacheManager);
  for (const int id : {NOTOSANS_12_FONT_ID, NOTOSANS_14_FONT_ID, NOTOSANS_16_FONT_ID, NOTOSANS_18_FONT_ID,
                       UI_10_FONT_ID, UI_12_FONT_ID, SMALL_FONT_ID}) {
    renderer.insertFont(id, pretendardFontFamily);
  }

  // Discover and load SD card fonts
  sdFontSystem.begin(renderer);

  LOG_DBG("MAIN", "Fonts setup");
}

void setup() {
  registerLogLoopTask();
  BoardConfig::holdPowerRails();

#ifdef ENABLE_SERIAL_LOG
#ifdef CROSSPOINT_WAIT_FOR_USB_SERIAL
  // Development builds preserve reliable early CDC logs; release builds let
  // enumeration proceed asynchronously so users do not pay this startup cost.
  delay(250);
#endif
  Serial.begin(115200);
#if LOG_SERIAL_HAS_TX_TIMEOUT
  logSerial.setTxTimeoutMs(1);  // This is a load-bearing 1. Do not modify.
#endif
#endif

  HalSystem::begin();
  constexpr char RUST_CHECK[] = "123456789";
  const auto* rustCheck = reinterpret_cast<const uint8_t*>(RUST_CHECK);
  const bool rustOk =
      xp_fnv1a64(rustCheck, sizeof(RUST_CHECK) - 1) == ZipFile::fnvHash64(RUST_CHECK, sizeof(RUST_CHECK) - 1) &&
      xp_crc32(rustCheck, sizeof(RUST_CHECK) - 1) == mz_crc32(0, rustCheck, sizeof(RUST_CHECK) - 1);
  LOG_INF("RUST", "ABI version %lu; self-check %s", static_cast<unsigned long>(xp_abi_version()),
          rustOk ? "OK" : "MISMATCH");
  // checkPanic() clears the watchdog capture marker after a successful SD
  // dump, so retain the boot classification for the later activity route.
  const bool rebootedFromPanic = HalSystem::isRebootFromPanic();

  // Read-and-clear so a panic later in setup() doesn't loop into silent reboot.
  // Bound the target range too — RTC_NOINIT memory is uninitialized on cold boot.
  const bool isSilentReboot = (silentRebootMagic == SILENT_REBOOT_MAGIC);
  const uint32_t snapshotTarget =
      (isSilentReboot && silentRebootTarget <= SILENT_REBOOT_TARGET_MAX) ? silentRebootTarget : 0;
  const bool silentRebootLightOn = isSilentReboot && (silentRebootPayload & SILENT_REBOOT_LIGHT_ON) != 0;
  silentRebootMagic = 0;
  silentRebootTarget = 0;
  silentRebootPayload = 0;

  gpio.begin();
  powerManager.begin();

  // Board TX-power ceiling. It can only be set once WiFi has started, so it is
  // applied on every STA/AP start rather than at each place that brings WiFi up.
  if (BoardConfig::ACTIVE.wifiMaxTxPower != 0) {
    const auto applyTxCap = [](arduino_event_id_t, arduino_event_info_t) {
      const esp_err_t err = esp_wifi_set_max_tx_power(static_cast<int8_t>(BoardConfig::ACTIVE.wifiMaxTxPower));
      if (err != ESP_OK) LOG_ERR("WIFI", "TX power cap failed: %d", err);
    };
    WiFi.onEvent(applyTxCap, ARDUINO_EVENT_WIFI_STA_START);
    WiFi.onEvent(applyTxCap, ARDUINO_EVENT_WIFI_AP_START);
  }

  const auto wakeupReason = gpio.getWakeupReason();
  // Sample the wake hold now — a click wake is released within milliseconds of
  // boot — but defer the sleep-or-boot decision until SETTINGS is loaded below:
  // click-to-wake is a setting, and an X4 battery power-off cuts all power, so
  // only SD state survives to the next boot.
  // The Metalio boots after the button is released, so it skips the check.
  const bool wakeHoldVerified = wakeupReason != HalGPIO::WakeupReason::PowerButton || BoardConfig::isMetalioEInk4() ||
                                gpio.verifyPowerButtonWakeup();

  // X4 Pro and X4 Classic both map BTN_UP to GPIO0 — an ESP32-S3 boot strap — so
  // gate recovery on the non-strap Down key (GPIO7) to avoid a stuck-in-recovery loop.
  const auto recoveryButton = (BoardConfig::isX4Pro() || BoardConfig::isX4Classic()) ? MappedInputManager::Button::Down
                                                                                     : MappedInputManager::Button::Up;
  // The Picco has no second app slot to flash into (partitions_picco.csv).
  const bool recoveryFirmwareMode = wakeupReason == HalGPIO::WakeupReason::PowerButton && !BoardConfig::isPaperMono() &&
                                    !BoardConfig::isPicco() && mappedInputManager.isPressed(recoveryButton);

  halTiltSensor.begin();
  halClock.begin();

#if FREEINK_DEVICE_X4 || FREEINK_DEVICE_X3
  LOG_INF("MAIN", "Hardware detect: %s", gpio.deviceIsX3() ? "X3" : "X4");
#else
  LOG_INF("MAIN", "Device: %s", BoardConfig::ACTIVE.name);
#endif

  // SD Card Initialization
  // We need 6 open files concurrently when parsing a new chapter
  if (!Storage.begin()) {
    LOG_ERR("MAIN", "SD card initialization failed");
    setupDisplayAndFonts(isSilentReboot);
    activityManager.goToFullScreenMessage("SD card error", EpdFontFamily::BOLD);
    return;
  }

  HalSystem::checkPanic();

  APP_STATE.loadFromFile();
  const bool isSleepWake = wakeupReason == HalGPIO::WakeupReason::PowerButton;
  const bool isPersistedSleepWake = isSleepWake && !APP_STATE.showBootScreen;

  if (recoveryFirmwareMode) {
    LOG_INF("MAIN", "Recovery firmware mode (%s + POWER held at boot)",
            (BoardConfig::isX4Pro() || BoardConfig::isX4Classic()) ? "DOWN" : "UP");
  }

  // Touch boards default the reader menu to the toolbar overlay instead of the
  // full-screen list. Seeded before the load: fromJson() falls back to the
  // in-memory value only when the file carries no readerMenuStyle key, so a
  // user's saved choice (either style) still wins.
  if (gpio.hasTouch()) {
    SETTINGS.readerMenuStyle = CrossPointSettings::READER_MENU_TOOLBAR;
  }
  SETTINGS.loadFromFile();
  // Push the saved timezone's POSIX rule into the clock (migrating the legacy
  // UTC-offset setting on first boot after the update).
  timezones::applyToClock();
  RECENT_BOOKS.loadFromFile();
  I18N.setLanguage(static_cast<Language>(SETTINGS.language));
  KOREADER_STORE.loadFromFile();
  OPDS_STORE.loadFromFile();
  OPDS_TOKENS.loadFromFile();
  LCP_PASSPHRASES.loadFromFile();
  UITheme::getInstance().reload();
  ButtonNavigator::setMappedInputManager(mappedInputManager);
  pluginevents::refreshSubscriptions();
  // Seed the system clock from the battery-backed RTC: on RTC boards it is the
  // only real clock across power-off, and time() is what plugin event
  // timestamps, TLS and file dates read. Placed before trustedtime::init(),
  // whose floor restore vetoes a lagging RTC and restores the floor instead.
  struct tm rtcLocal;
  if (halClock.localTime(rtcLocal)) {
    // localTime() renders the RTC's UTC epoch under the TZ rule applied above,
    // so mktime() inverts it exactly (tm_isdst included).
    trustedtime::adopt(static_cast<int64_t>(mktime(&rtcLocal)));
    LOG_INF("CLK", "RTC clock read: %04d-%02d-%02d %02d:%02d", rtcLocal.tm_year + 1900, rtcLocal.tm_mon + 1,
            rtcLocal.tm_mday, rtcLocal.tm_hour, rtcLocal.tm_min);
  }
  // Restore the monotonic clock floor before anything reads time() (event
  // timestamps, loan-expiry checks).
  trustedtime::init();
  bleturner::begin(pageturner::host, SETTINGS.ble);

  // Brightness and warmth are always restored. A normal wake starts with the
  // light off unless Restore Light on Wake is enabled; silent maintenance
  // reboots replay the live state captured at restart, so they neither go dark
  // nor light up against the user's wake preference. A switch bound to the
  // frontlight sets its initial state on normal wake.
  const bool restoreLightOn = isSilentReboot ? silentRebootLightOn
                              : slideSwitchOwnsLight()
                                  ? gpio.isToggleSwitchOn()
                                  : (SETTINGS.frontlightOn != 0 && SETTINGS.frontlightRestoreOnWake != 0);
  Frontlight.begin(SETTINGS.frontlightBrightness, SETTINGS.frontlightWarmth, restoreLightOn);

  switch (wakeupReason) {
    case HalGPIO::WakeupReason::PowerButton:
      // With Short Power Button Press = Sleep, a single click wakes on any
      // device; otherwise the button must still be held (ghost-wake debounce).
      // Picco: plugging in USB pulses the wake line; power on, as stock does.
      if (!wakeHoldVerified && SETTINGS.shortPwrBtn != CrossPointSettings::SHORT_PWRBTN::SLEEP &&
          !(FREEINK_DEVICE_PICCO && gpio.isUsbConnected())) {
        LOG_DBG("MAIN", "Power-button wake not held through verification, sleeping");
        Storage.prepareForDeepSleep();
        powerManager.startDeepSleep(gpio);
      }
      wakePowerReleasePending = true;
      break;
    case HalGPIO::WakeupReason::AfterUSBPower:
      // Most devices return to sleep after a USB-powered cold boot.
      LOG_DBG("MAIN", "Wakeup reason: After USB Power");
#if FREEINK_DEVICE_X4PRO || FREEINK_DEVICE_X4CLASSIC || FREEINK_DEVICE_PAPERMONO || FREEINK_DEVICE_EEGO_A4 || \
    FREEINK_DEVICE_METALIO_EINK4 || FREEINK_DEVICE_PICCO
      // X4 Pro must stay awake so USB Serial/JTAG remains available after leaving
      // USB Drive and reconnecting the cable. Paper Mono has no armable GPIO wake
      // (its button is behind the PMIC). Metalio also needs native USB available
      // after a USB-powered boot, as does the Picco. EEGO A4's post-flash reset reads as
      // POWERON (native-USB), so a flash would otherwise be misclassified as a
      // USB-power cold boot and sleep. Sleeping any of these here would strand
      // the device in a USB-replug boot loop (or sleep right after a flash).
      break;
#else
      Storage.prepareForDeepSleep();
      powerManager.startDeepSleep(gpio);
      break;
#endif
    case HalGPIO::WakeupReason::AfterFlash:
      // After flashing, just proceed to boot
    case HalGPIO::WakeupReason::Other:
    default:
      break;
  }

  LOG_DBG("MAIN", "Starting CrossPoint version " CROSSPOINT_VERSION);
  applySlideSwitchAtWake();

  // Resolve the single boot-presentation decision. Skipping the splash also
  // skips the panel-clearing pass and the X3 initial-full-sync arming (see
  // HalDisplay::begin), so the first paint is FAST_REFRESH (~500ms) over the
  // retained frame and input dispatches against a visible UI.
  // Only a verified deep-sleep wake may use the one-shot persisted flag.
  // Otherwise a stale flag could suppress the splash on a cold boot.
  const BootResume resume = isSilentReboot         ? BootResume::Silent
                            : isPersistedSleepWake ? BootResume::SplashlessWake
                                                   : BootResume::Splash;
  bool allowFastInitialReaderRefresh = false;
  bool needsWakeRefresh = false;

  setupDisplayAndFonts(resume != BootResume::Splash);

  switch (resume) {
    case BootResume::Silent:
      // Splash skipped: the routing block below picks the target activity; the
      // panel keeps showing the pre-reboot popup until that first paint lands.
      break;
    case BootResume::SplashlessWake:
      // One-shot flag: re-arm the splash for the next ordinary boot. Save
      // before any painting so a hang in the blocking paint path can't strand
      // us in a splashless-with-no-frame loop on the next boot.
      APP_STATE.showBootScreen = true;
      APP_STATE.saveToFile();
      if (Storage.exists(SLEEP_FRAME_FILE) && loadSleepFrameBuffer()) {
        if (gpio.deviceIsX3()) {
          // begin() clears the X3 controller RAM, so restore the saved frame as
          // the baseline for the first reader paint without refreshing the panel.
          renderer.cleanupGrayscaleWithFrameBuffer();
          allowFastInitialReaderRefresh = true;
        }
      } else {
        // Clean the retained sleep image as part of the first Home paint.
        needsWakeRefresh = true;
      }
      break;
    case BootResume::Splash:
      activityManager.goToBoot();
      break;
  }

  // Output polarity is resolved per render by ActivityManager (night mode
  // inverts only the reading surfaces), so nothing to restore here.

  if (recoveryFirmwareMode) {
    // Skip normal home/reader routing: jump straight into the SD firmware picker.
    activityManager.replaceActivity(
        std::make_unique<SdFirmwareUpdateActivity>(renderer, mappedInputManager, /*recoveryMode=*/true));
  } else if (rebootedFromPanic) {
    // If we rebooted from a panic, go to crash report screen to show the panic info
    activityManager.goToCrashReport();
  } else if (resume == BootResume::Silent && snapshotTarget == SILENT_REBOOT_TARGET_READER &&
             !APP_STATE.openEpubPath.empty()) {
    activityManager.goToReader(APP_STATE.openEpubPath);
  } else if (resume == BootResume::Silent && snapshotTarget == SILENT_REBOOT_TARGET_JOIN_NETWORK) {
    // Rebooted on the way *into* File Transfer > Join Network for a fresh heap;
    // resume that flow directly instead of landing on home.
    activityManager.goToJoinNetwork();
  } else if (resume == BootResume::Silent && snapshotTarget == SILENT_REBOOT_TARGET_SETTINGS) {
    // Back out of the WiFi rows and the user is where they left off, not on Home.
    activityManager.goToSettings(SettingsSection::Network);
  } else if (resume == BootResume::Silent) {
    // target == home (or reader with no open book): land on home — don't fall
    // through to the sleep-wake "resume reader" logic, which fires on stale
    // openEpubPath + lastSleepFromReader from a prior session.
    activityManager.goHome();
  } else if (APP_STATE.openEpubPath.empty() || !APP_STATE.lastSleepFromReader ||
             mappedInputManager.isPressed(MappedInputManager::Button::Back) || APP_STATE.readerActivityLoadCount > 0) {
    // Boot to home screen if no book is open, last sleep was not from reader, back button is held, or reader activity
    // crashed (indicated by readerActivityLoadCount > 0)
    activityManager.goHome(HomeMenuItem::NONE, needsWakeRefresh);
  } else {
    // Clear app state to avoid getting into a boot loop if the epub doesn't load
    const auto path = APP_STATE.openEpubPath;
    APP_STATE.openEpubPath = "";
    APP_STATE.readerActivityLoadCount++;
    APP_STATE.saveToFile();
    activityManager.goToReader(path, allowFastInitialReaderRefresh);
  }

  if (resume == BootResume::Silent) {
    // Block until the first paint physically completes. refreshDisplay()
    // waits on the panel BUSY pin so when this returns the user can see the
    // new activity. Without the wait, an edge captured by gpio.update()
    // during boot dispatches against an invisible Home and the default
    // selectorIndex=0 opens the most-recent book.
    activityManager.requestUpdateAndWait();
    // Absorb any button held at this point into currentState as a non-edge:
    // two gpio.update() calls separated by > InputManager's 5ms debounce
    // transition the held bit through lastDebounceTime into currentState
    // without setting pressedEvents, so the first loop()'s own gpio.update()
    // sees state == currentState and emits nothing.
    gpio.update();
    delay(10);
    gpio.update();
  }

  allowSleepAt = millis() + 2000;
  XpAppEvent bootInput{.kind = XP_APP_BOOT_INPUT_STATE};
  bootInput.value.boot_input = {static_cast<uint32_t>(allowSleepAt), static_cast<uint8_t>(wakePowerReleasePending)};
  xp_app_event(&bootInput);
#ifdef CROSSPOINT_UI_ORACLE
  uiOracleEnter(renderer, mappedInputManager);  // Test-only activity fixtures.
#endif
}

void loop() {
  // Emit the previous pass before the next pass can produce immediate SDK logs.
  drainLogs();
  activityManager.loop();
}
