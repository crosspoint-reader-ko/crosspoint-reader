#pragma once
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <vector>

#include "xp_display.h"

class PanelCapture {
 public:
  struct Transaction {
    std::vector<uint16_t> bytes;
    bool operator==(const Transaction& other) const { return bytes == other.bytes; }
  };
  std::vector<Transaction> trace;
  XpDisplaySource* resident = nullptr;
  unsigned residentOperations = 0;

  PanelCapture() {
    XpDisplayConfig config{XP_DISPLAY_ABI_VERSION, sizeof(XpDisplayConfig), XP_DISPLAY_UC8253_X3, 0, 792, 528};
    assert(xp_display_init(state, sizeof(state), &config) == XP_DISPLAY_OK);
    bus.abi_version = XP_DISPLAY_BUS_VERSION;
    bus.struct_size = sizeof(bus);
    bus.ctx = this;
    bus.cmd = [](void* c, uint8_t v) { self(c).single(v); };
    bus.data8 = [](void* c, uint8_t v) { self(c).single(256 + v); };
    bus.data_span = [](void* c, const uint8_t* p, uint16_t n) {
      auto& s = self(c);
      s.begin();
      s.data(p, n);
      s.end();
    };
    bus.cmd_data = [](void* c, uint8_t v, const uint8_t* p, uint16_t n) {
      auto& s = self(c);
      s.begin();
      s.add(v);
      s.data(p, n);
      s.end();
    };
    bus.txn_begin = [](void* c) { self(c).begin(); };
    bus.txn_end = [](void* c) { self(c).end(); };
    bus.txn_cmd = [](void* c, uint8_t v) { self(c).add(v); };
    bus.txn_data = [](void* c, uint8_t v) { self(c).add(256 + v); };
    bus.txn_write = [](void* c, const uint8_t* p, uint16_t n) { self(c).data(p, n); };
    bus.reset = [](void*, uint16_t) {};
    bus.reset_level = [](void*, uint8_t) {};
    bus.busy_level = [](void*) -> uint8_t { return 1; };
    bus.busy_wait = [](void*, uint32_t, uint32_t) {};
    bus.refresh_wait = [](void*, uint32_t) {};
    bus.delay_ms = [](void*, uint32_t) {};
    bus.delay_us = [](void*, uint32_t) {};
    bus.clock_ms = [](void* c) -> uint32_t { return self(c).clock++; };
    bus.probe = [](void*, uint32_t, uint32_t) -> uint32_t { return 0; };
    bus.plane = [](void* c, uint8_t cmd, const uint8_t* p, uint32_t n, uint16_t stride, uint8_t dir,
                   uint8_t transform) -> uint32_t {
      assert(stride && n % stride == 0 && transform == XP_DISPLAY_BYTES_IDENTITY);
      auto& s = self(c);
      s.single(cmd);
      s.begin();
      for (unsigned i = 0; i < n; i += stride)
        s.data(p + (dir == XP_DISPLAY_ROWS_REVERSE ? n - i - stride : i), stride);
      s.end();
      return XP_DISPLAY_OK;
    };
  }
  ~PanelCapture() {
    assert(!selected);
    xp_display_drop(state);
  }
  void operation(uint32_t op, const uint8_t* p, uint32_t n, unsigned mode = 0, unsigned row = 0, unsigned rows = 0,
                 unsigned arg = 0) {
    XpDisplayRequest r{};
    r.struct_size = sizeof(r);
    r.operation = op;
    r.data = p;
    r.data_len = n;
    r.mode = mode;
    r.arg = arg;
    r.y = row;
    r.height = rows;
    uint32_t result = 0;
    if (op == XP_DISPLAY_OP_GRAY_PRECONDITION) {
      r.width = 792;
      r.height = 528;
    }
    if (resident && (op == XP_DISPLAY_OP_DISPLAY || op == XP_DISPLAY_OP_GRAY_BASE ||
                     op == XP_DISPLAY_OP_DISPLAY_FINISH || op == XP_DISPLAY_OP_GRAY_CLEANUP)) {
      ++residentOperations;
      r.flags |= XP_DISPLAY_FLAG_RESIDENT_SOURCE;
      assert(xp_display_execute_source(state, &bus, &r, resident, &result) == XP_DISPLAY_OK);
    } else {
      assert(xp_display_execute(state, &bus, &r, &result) == XP_DISPLAY_OK);
    }
  }

 private:
  XpDisplayBus bus{};
  alignas(XP_DISPLAY_STATE_ALIGN) uint8_t state[XP_DISPLAY_UC8253_X3_STATE_BYTES]{};
  bool selected = false;
  uint32_t clock = 0;
  static PanelCapture& self(void* raw) { return *static_cast<PanelCapture*>(raw); }
  void begin() {
    assert(!selected);
    selected = true;
    trace.emplace_back();
  }
  void end() {
    assert(selected);
    selected = false;
  }
  void add(uint16_t b) {
    assert(selected);
    trace.back().bytes.push_back(b);
  }
  void data(const uint8_t* p, unsigned n) {
    for (unsigned i = 0; i < n; i++) add(256 + p[i]);
  }
  void single(uint16_t v) {
    begin();
    add(v);
    end();
  }
};
