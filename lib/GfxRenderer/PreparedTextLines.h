#pragma once

#include <cstddef>

// Lines are packed as consecutive NUL-terminated strings in caller-owned storage.
// A false result leaves count zero. The width callback receives complete C strings.
class PreparedTextLines {
 public:
  using Width = int (*)(void*, const char*);
  static size_t capacity(size_t length, size_t maxLines);
  static bool emit(const char* text, int maxWidth, int maxLines, bool wrap, Width width, void* context, char* storage,
                   size_t capacity, size_t& count);
};
