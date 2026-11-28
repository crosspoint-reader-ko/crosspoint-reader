#include "ScreenHeap.h"

#include <unistd.h>

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <limits>
#include <new>
#ifdef __APPLE__
#include <malloc/malloc.h>
#endif

extern "C" size_t xp_test_allocation_attempts();

namespace {
bool band, preparing, failed;
const char* watchedWidth;
size_t totalBytes, requests, allowed = std::numeric_limits<size_t>::max(), rustBefore;

struct Request {
  char kind;
  size_t count, size;
};
Request sequence[16384];
size_t sequenceSize;
bool observing;
void observe(char kind, size_t count, size_t size) {
  if (!observing) return;
  if (sequenceSize == sizeof(sequence) / sizeof(*sequence)) std::abort();
  sequence[sequenceSize++] = {kind, count, size};
}

void rejectCAllocation() {
  if (band || preparing) {
    constexpr char message[] = "C allocation during prepared screen pass\n";
    const auto written = write(STDERR_FILENO, message, sizeof(message) - 1);
    (void)written;
    std::abort();
  }
}

void* rawMalloc(size_t bytes);

void* allocate(size_t bytes, bool checked) {
  observe(checked ? 'N' : 'n', 1, bytes);
  if (band) {
    std::fprintf(stderr, "C++ allocation of %zu bytes during band paint\n", bytes);
    std::abort();
  }
  if (preparing) {
    if (!checked) {
      std::fprintf(stderr, "Unchecked allocation of %zu bytes during preparation\n", bytes);
      std::abort();
    }
    if (requests++ == allowed) {
      failed = true;
      return nullptr;
    }
    totalBytes += bytes;
  }
  return rawMalloc(bytes ? bytes : 1);
}
}  // namespace

namespace screenHeap {
void watchWidth(const char* label) { watchedWidth = label; }
void measuredWidth(const char* label) {
  if (band && watchedWidth && label && std::strcmp(watchedWidth, label) == 0) std::abort();
}
void beginSequence() {
  sequenceSize = 0;
  observing = true;
}
void printSequence() {
  observing = false;
  for (size_t i = 0; i < sequenceSize; ++i) {
    std::printf("%c %zu %zu\n", sequence[i].kind, sequence[i].count, sequence[i].size);
  }
}
void beginBand() {
  endBand();
  band = true;
  preparing = false;
  rustBefore = xp_test_allocation_attempts();
}
void endBand() {
  if (band && rustBefore != xp_test_allocation_attempts()) {
    std::fprintf(stderr, "Rust heap request during band paint\n");
    std::abort();
  }
  band = false;
}
void beginPreparation() {
  preparing = true;
  totalBytes = 0;
  requests = 0;
  failed = false;
}
void endPreparation() { preparing = false; }
void failAfter(size_t count) { allowed = count; }
size_t preparationRequests() { return requests; }
size_t heldBytes() { return totalBytes; }
bool injected() { return failed; }
}  // namespace screenHeap

void* operator new(size_t n) {
  if (auto* p = allocate(n, false)) return p;
  std::abort();
}
void* operator new[](size_t n) { return ::operator new(n); }
void* operator new(size_t n, const std::nothrow_t&) noexcept { return allocate(n, true); }
void* operator new[](size_t n, const std::nothrow_t&) noexcept { return allocate(n, true); }
void operator delete(void* p) noexcept { std::free(p); }
void operator delete[](void* p) noexcept { std::free(p); }
void operator delete(void* p, size_t) noexcept { std::free(p); }
void operator delete[](void* p, size_t) noexcept { std::free(p); }

#ifdef __APPLE__
namespace {
void* rawMalloc(size_t n) { return malloc_zone_malloc(malloc_default_zone(), n); }
}  // namespace
extern "C" void* malloc(size_t n) {
  observe('m', 1, n);
  rejectCAllocation();
  return rawMalloc(n);
}
extern "C" void* calloc(size_t n, size_t size) {
  observe('c', n, size);
  rejectCAllocation();
  return malloc_zone_calloc(malloc_default_zone(), n, size);
}
extern "C" void* realloc(void* p, size_t n) {
  observe('r', 1, n);
  rejectCAllocation();
  return malloc_zone_realloc(p ? malloc_zone_from_ptr(p) : malloc_default_zone(), p, n);
}
#else
extern "C" void* __real_malloc(size_t);
extern "C" void* __real_calloc(size_t, size_t);
extern "C" void* __real_realloc(void*, size_t);
namespace {
void* rawMalloc(size_t n) { return __real_malloc(n); }
}  // namespace
extern "C" void* __wrap_malloc(size_t n) {
  observe('m', 1, n);
  rejectCAllocation();
  return __real_malloc(n);
}
extern "C" void* __wrap_calloc(size_t n, size_t size) {
  observe('c', n, size);
  rejectCAllocation();
  return __real_calloc(n, size);
}
extern "C" void* __wrap_realloc(void* p, size_t n) {
  observe('r', 1, n);
  rejectCAllocation();
  return __real_realloc(p, n);
}
#endif
