#pragma once
#include <cstddef>
#define MALLOC_CAP_INTERNAL 1
#define MALLOC_CAP_8BIT 2
#define MALLOC_CAP_SPIRAM 4
void* heap_caps_malloc(size_t, unsigned);
void heap_caps_free(void*);
