#pragma once
using intr_handle_t = void*;
#define ESP_INTR_FLAG_IRAM 1
#define ESP_OK 0
int esp_intr_alloc(int, int, void (*)(void*), void*, intr_handle_t*);
int esp_intr_free(intr_handle_t);
int esp_intr_disable(intr_handle_t);
int esp_intr_enable(intr_handle_t);
