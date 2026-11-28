#pragma once

struct TextProfile {
  const char* name;
  int width, height;
  bool touch;
  int top, right, bottom, left, headerOffset, radius, bottomRadius, statusOffset;
};
void visitTextProfiles(void (*visit)(TextProfile));
