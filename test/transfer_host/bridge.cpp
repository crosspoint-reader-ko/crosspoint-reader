#include <xp_display.h>

#include <cassert>
#include <cstddef>
#include <cstdlib>
extern "C" bool freeink_x3_reverse_band(void*, const uint8_t*, size_t);
extern "C" uint32_t host_init(void*, size_t, uint16_t, uint16_t);
extern "C" uint32_t host_run(void*, const void*, uint32_t, uint32_t, uint32_t, uint32_t, uint16_t, uint16_t,
                             const uint8_t*, size_t, void*, uint32_t*);
extern "C" const uint8_t* host_paint(XpDisplaySource* s, uint16_t y, uint16_t rows) {
  assert(s && s->rows == 80 && s->width == 792 && size_t(rows) * 99 <= s->capacity);
  return s->paint(s->ctx, s->scratch, y, rows) == 0 ? s->scratch : nullptr;
}
extern "C" uint32_t host_bus(const XpDisplayBus* bus, unsigned op, unsigned a, unsigned b, const uint8_t* data,
                             size_t n) {
  void* ctx = bus->ctx;
  switch (op) {
    case 0:
      bus->cmd(ctx, a);
      break;
    case 1:
      bus->data8(ctx, a);
      break;
    case 2:
      bus->data_span(ctx, data, n);
      break;
    case 3:
      bus->cmd_data(ctx, a, data, n);
      break;
    case 4:
      bus->txn_begin(ctx);
      break;
    case 5:
      bus->txn_cmd(ctx, a);
      break;
    case 6:
      bus->txn_data(ctx, a);
      break;
    case 7:
      bus->txn_write(ctx, data, n);
      break;
    case 8:
      bus->txn_end(ctx);
      break;
    case 9:
      return freeink_x3_reverse_band(ctx, data, n) ? XP_DISPLAY_OK : XP_DISPLAY_INVALID;
    case 10:
      return bus->plane(ctx, a, data, n, b & 65535, b >> 16, XP_DISPLAY_BYTES_IDENTITY);
    case 11:
      bus->reset(ctx, a);
      break;
    case 12:
      bus->reset_level(ctx, a);
      break;
    case 13:
      return bus->busy_level(ctx);
    case 14:
      bus->busy_wait(ctx, a, b);
      break;
    case 15:
      bus->refresh_wait(ctx, a);
      break;
    case 16:
      bus->delay_ms(ctx, a);
      break;
    case 17:
      bus->delay_us(ctx, a);
      break;
    case 18:
      return bus->clock_ms(ctx);
    case 19:
      return bus->probe(ctx, a, b);
    default:
      std::abort();
  }
  return 0;
}
uint32_t xp_display_init_v2(void* s, uint32_t size, const XpDisplayConfig* c, const XpDisplayInitOptions*) {
  assert(c->controller == XP_DISPLAY_UC8253_X3);
  return host_init(s, size, c->width, c->height);
}
uint32_t xp_display_execute_source(void* s, const XpDisplayBus* b, const XpDisplayRequest* r, XpDisplaySource* pixels,
                                   uint32_t* out) {
  return host_run(s, b, r->operation, r->mode, r->flags, r->arg, r->y, r->height, r->data, r->data_len, pixels, out);
}
uint32_t xp_display_execute(void* s, const XpDisplayBus* b, const XpDisplayRequest* r, uint32_t* out) {
  return xp_display_execute_source(s, b, r, nullptr, out);
}
void xp_display_drop(void*) {}
uint32_t xp_display_capabilities(const void*, uint32_t) { std::abort(); }
void xp_display_x3_default_config(XpDisplayX3Config*, const uint8_t**) { std::abort(); }
uint32_t xp_display_abort(void*) { std::abort(); }
uint32_t xp_display_extra(void*, uint32_t, const void*, uint32_t, uint32_t) { std::abort(); }
