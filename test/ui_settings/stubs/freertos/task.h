#pragma once

#include <cassert>
#include <thread>

inline thread_local void (*onTaskDelay)() = nullptr;

inline void vTaskDelay(unsigned ticks) {
  assert(ticks == 1);
  if (onTaskDelay) onTaskDelay();
  std::this_thread::yield();
}
