#pragma once

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <vector>

// Compare a single visit immediately, including the full guard rows on both sides.
template <class Raster, class Paint>
void checkBandPaintRows(const Raster& reference, int height, int stride, uint8_t background, int row, int rows,
                        uint8_t sentinel, Paint& paint) {
  if (stride <= 0 || row < 0 || rows <= 0 || row > height - rows || reference.size() != size_t(height) * stride)
    std::abort();
  std::vector<uint8_t> storage((rows + 2) * stride, sentinel);
  auto pixels = storage.data() + stride;
  std::fill_n(pixels, rows * stride, background);
  paint(pixels, row, rows);
  for (int j = 0; j < int(storage.size()); ++j) {
    const int offset = j - stride;
    const bool guard = offset < 0 || offset >= rows * stride;
    const auto expected = guard ? sentinel : reference[row * stride + offset];
    if (storage[j] != expected) {
      std::fprintf(stderr, "%s mismatch at band row %d, offset %d, rows %d\n", guard ? "guard" : "pixel", row, offset,
                   rows);
      std::abort();
    }
  }
}

// Each invocation starts from the same backing bytes. Compare each visit before another paint can hide a mismatch.
template <class Raster, class Paint>
void checkBandPaint(const Raster& reference, int height, int stride, uint8_t background, Paint paint) {
  if (height <= 0 || stride <= 0 || reference.size() != size_t(height) * stride) std::abort();
  for (int band : {16, 37, std::max(1, height - 1), height}) {
    const int last = (height - 1) / band;
    for (bool reverse : {false, true}) {
      for (int i = 0; i <= last; ++i) {
        const int row = (reverse ? last - i : i) * band;
        const int rows = std::min(band, height - row);
        const uint8_t sentinel = reverse ? 0xb6 : 0x4d;
        checkBandPaintRows(reference, height, stride, background, row, rows, sentinel, paint);
      }
    }
  }
}
