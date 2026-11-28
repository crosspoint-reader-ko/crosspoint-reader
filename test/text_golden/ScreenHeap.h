#pragma once

#include <cstddef>

namespace screenHeap {
void watchWidth(const char* label);
void measuredWidth(const char* label);
void beginSequence();
void printSequence();
void beginBand();
void endBand();
void beginPreparation();
void endPreparation();
void failAfter(size_t count);
size_t preparationRequests();
size_t heldBytes();
bool injected();
}  // namespace screenHeap
