#pragma once

#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include <atomic>
#include <cstdint>

// Peterson's lock for the one input task and one render task.
class SettingsRowsLock {
 public:
  enum class Owner : uint8_t { Input, Render };
  struct State {
    std::atomic<bool> interested[2]{{false}, {false}};
    std::atomic<uint8_t> turn{0};
  };

  SettingsRowsLock(State& state, Owner owner) : state(state), own(static_cast<uint8_t>(owner)) {
    const uint8_t other = 1 - own;
    state.interested[own].store(true);
    state.turn.store(other);
    while (state.interested[other].load() && state.turn.load() == other) {
      vTaskDelay(1);
    }
  }
  ~SettingsRowsLock() { state.interested[own].store(false); }
  SettingsRowsLock(const SettingsRowsLock&) = delete;
  SettingsRowsLock& operator=(const SettingsRowsLock&) = delete;

 private:
  State& state;
  const uint8_t own;
};
