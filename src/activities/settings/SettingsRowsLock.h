#pragma once

#include <freertos/FreeRTOS.h>
#include <freertos/event_groups.h>

#include <atomic>
#include <cstdint>

// Only the input task rebuilds section rows and only the render task paints them.
class SettingsRowsLock {
 public:
  enum class Owner : uint32_t { Input = 1, Render = 2 };

  explicit SettingsRowsLock(Owner owner) : ownBit(static_cast<uint32_t>(owner)) {
    if (claims.fetch_or(ownBit) != 0) {
      xEventGroupWaitBits(handoff, ownBit, pdTRUE, pdTRUE, portMAX_DELAY);
    }
  }
  ~SettingsRowsLock() {
    const auto other = claims.fetch_and(~ownBit) & ~ownBit;
    // The waiting task still has its claim. A second draw must queue behind it.
    if (other) xEventGroupSetBits(handoff, other);
  }
  SettingsRowsLock(const SettingsRowsLock&) = delete;
  SettingsRowsLock& operator=(const SettingsRowsLock&) = delete;

 private:
  static inline StaticEventGroup_t storage{};
  static inline const EventGroupHandle_t handoff = xEventGroupCreateStatic(&storage);
  static inline std::atomic<uint32_t> claims{0};
  const uint32_t ownBit;
};
