#pragma once
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <string>

// A matrix run records the legacy full paint after the live owner has matched
// it. An ordinary individual CTest run needs no output files.
template <class Bytes>
void recordOwnerReference(const char* screen, unsigned orientation, bool inverted, const Bytes& pixels) {
  const auto* directory = std::getenv("FBF_TEST_REFERENCES");
  if (!directory) return;
  const auto name = std::string(screen) + "-" + std::to_string(orientation) + "-" + (inverted ? "1" : "0") + ".bin";
  const auto path = std::filesystem::path(directory) / name;
  FILE* file = std::fopen(path.c_str(), "wbx");
  if (!file || std::fwrite(pixels.data(), 1, pixels.size(), file) != pixels.size() || std::fclose(file)) {
    std::fprintf(stderr, "Could not record unique full paint %s\n", path.c_str());
    std::exit(1);
  }
}
