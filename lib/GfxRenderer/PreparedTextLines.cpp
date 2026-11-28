#include "PreparedTextLines.h"

#include <algorithm>
#include <cstdint>
#include <cstring>

namespace {
const char* nextCharacter(const char* p, const char* end) {
  ++p;
  while (p < end && (static_cast<unsigned char>(*p) & 0xc0) == 0x80) ++p;
  return p;
}

void copyLine(char* destination, const char* start, const char* end) {
  const size_t bytes = end - start;
  memcpy(destination, start, bytes);
  destination[bytes] = '\0';
}

void truncate(char* out, const char* start, const char* end, int limit, PreparedTextLines::Width width, void* context) {
  copyLine(out, start, end);
  if (width(context, out) <= limit) return;
  size_t low = 0;
  size_t high = 0;
  for (const char* p = start; p < end; ++p) {
    if ((static_cast<unsigned char>(*p) & 0xc0) != 0x80) ++high;
  }
  const auto candidate = [&](size_t characters) {
    const char* p = start;
    while (p < end && characters--) p = nextCharacter(p, end);
    memcpy(out, start, p - start);
    memcpy(out + (p - start), "…", 4);
  };
  while (low < high) {
    const size_t mid = low + (high - low + 1) / 2;
    candidate(mid);
    if (width(context, out) < limit)
      low = mid;
    else
      high = mid - 1;
  }
  candidate(low);
}
}  // namespace

size_t PreparedTextLines::capacity(size_t length, size_t maxLines) {
  // Each emitted line consumes at least one input byte, except an empty truncation.
  const size_t extra = std::min(length, maxLines);
  if (length > SIZE_MAX - 4 || extra > SIZE_MAX - length - 4) return 0;
  return length + extra + 4;
}

bool PreparedTextLines::emit(const char* text, int maxWidth, int maxLines, bool wrap, Width width, void* context,
                             char* storage, size_t available, size_t& count) {
  count = 0;
  if (wrap && (!text || !*text || maxWidth <= 0 || maxLines <= 0)) return true;
  if (!wrap && (!text || maxWidth <= 0)) {
    if (!storage || !available) return false;
    storage[0] = '\0';
    count = 1;
    return true;
  }
  const size_t length = strlen(text);
  const size_t needed = capacity(length, wrap ? maxLines : 1);
  if (!needed || !storage || available < needed) return false;

  const char* end = text + length;
  if (!wrap) {
    truncate(storage, text, end, maxWidth, width, context);
    count = 1;
    return true;
  }

  const char* current = nullptr;
  const char* p = text;
  while (p < end) {
    if (count + 1 == static_cast<size_t>(maxLines)) {
      truncate(storage, current ? current : p, end, maxWidth, width, context);
      ++count;
      return true;
    }
    const char* space = static_cast<const char*>(memchr(p, ' ', end - p));
    const char* wordEnd = space ? space : end;
    const char* start = current ? current : p;
    copyLine(storage, start, wordEnd);
    if (width(context, storage) <= maxWidth) {
      if (wordEnd > start) current = start;
      p = space ? space + 1 : end;
      if (p == end && current) ++count;
      continue;
    }

    // The native wrapper drops the separator after a requeued final word.
    if (space && space + 1 == end) end = space;
    if (current) {
      copyLine(storage, current, p - 1);
      current = nullptr;
    } else {
      const char* fit = p;
      while (fit < wordEnd) {
        const char* next = nextCharacter(fit, wordEnd);
        copyLine(storage, p, next);
        if (fit != p && width(context, storage) > maxWidth) break;
        fit = next;
      }
      copyLine(storage, p, fit);
      p = fit == wordEnd && fit < end ? fit + 1 : fit;
    }
    storage += strlen(storage) + 1;
    ++count;
  }
  return true;
}
