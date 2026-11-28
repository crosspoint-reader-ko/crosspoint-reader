#pragma once

#include <cassert>
#include <condition_variable>
#include <mutex>
#include <semaphore>

struct StaticEventGroup_t {
  std::mutex mutex;
  std::condition_variable changed;
  uint32_t bits = 0;
};
using EventGroupHandle_t = StaticEventGroup_t*;
inline std::binary_semaphore inputWaitOrCompletion{0};
inline std::binary_semaphore renderWaitOrCompletion{0};
inline std::binary_semaphore* resumeInput = nullptr;

inline EventGroupHandle_t xEventGroupCreateStatic(StaticEventGroup_t* storage) { return storage; }
inline void xEventGroupWaitBits(EventGroupHandle_t group, uint32_t bit, int clear, int all, uint32_t timeout) {
  assert(clear && all && timeout == portMAX_DELAY);
  std::unique_lock lock(group->mutex);
  (bit == 1 ? inputWaitOrCompletion : renderWaitOrCompletion).release();
  if (bit == 1 && resumeInput) {
    lock.unlock();
    resumeInput->acquire();
    lock.lock();
  }
  group->changed.wait(lock, [&] { return (group->bits & bit) != 0; });
  group->bits &= ~bit;
}
inline void xEventGroupSetBits(EventGroupHandle_t group, uint32_t bits) {
  std::lock_guard lock(group->mutex);
  group->bits |= bits;
  group->changed.notify_all();
}
