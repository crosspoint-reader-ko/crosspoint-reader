#pragma once
#include <Memory.h>
#include <xp_page_paint.h>

#include <algorithm>
#include <cassert>
#include <cstring>
enum class SplashFault { None, Text, SceneBuild, Buffered, Scratch, Fonts, Band, LastMismatch };
inline SplashFault splashFault;
inline unsigned splashInjected, splashCompared, splashMatched;
inline bool splashScratchLive;
inline int splashHeight, splashStride;
inline const uint8_t* splashReference;
inline bool rejectSplashTarget(const XpGlyphTarget& target) {
  if (splashFault != (target.strip ? SplashFault::Band : SplashFault::Buffered) || splashInjected) return false;
  ++splashInjected;
  return true;
}
struct ReleaseSplashScratch {
  void operator()(uint8_t* bytes) const {
    assert(splashScratchLive);
    splashScratchLive = false;
    delete[] bytes;
  }
};
template <typename T>
std::unique_ptr<T, ReleaseSplashScratch> allocateSplash(size_t size) {
  if (splashFault == SplashFault::Scratch) {
    ++splashInjected;
    return nullptr;
  }
  static_assert(std::is_same_v<T, uint8_t[]>);
  auto bytes = makeUniqueNoThrow<T>(size);
  assert(!splashScratchLive);
  splashScratchLive = bool(bytes);
  return std::unique_ptr<T, ReleaseSplashScratch>(bytes.release());
}
inline int compareSplash(uint8_t* actual, const uint8_t* reference, size_t bytes) {
  const int row = splashCompared * 17;
  const int rows = std::min(17, splashHeight - row);
  assert(reference == splashReference + row * splashStride && bytes == size_t(rows * splashStride));
  if (splashFault == SplashFault::LastMismatch && row + rows == splashHeight) {
    ++splashInjected;
    actual[bytes - 1] ^= 1;
  }
  ++splashCompared;
  int result = std::memcmp(actual, reference, bytes);
  if (!result) ++splashMatched;
  return result;
}
