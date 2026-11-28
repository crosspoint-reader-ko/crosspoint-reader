#include <freertos/semphr.h>
#include <soc/spi_reg.h>
#include <soc/spi_struct.h>

#include <array>
#include <cassert>
#include <string>
#include <string_view>
#include <vector>

#include "bus/X3BandTransfer.h"
#include "driver/RustPanelDriver.h"

using namespace freeink;
namespace {
std::string fault, position, control;
unsigned cs = 1, dc = 1, irq = 0, cmd = 0, refreshes = 0, commands = 0, launches = 0, spiBytes = 0;
unsigned updates = 0, mask = 0, polls = 0, disables = 0, enables = 0, regs = 0, unregs = 0, allocs = 0, frees = 0;
unsigned ownerFailures = 0, paints = 0, raised = 0, terminalLogs = 0, rejected = 0, polledTails = 0;
bool gray = false;
bool recovered = false;
bool armed = false, marked = false, ownerRefuse = false, registered = false;
uint64_t now = 0, pollStart = 0, firstDisable = 0, firstSubmission = 0;
void (*completion)(void*) = nullptr;
void* owner = nullptr;
void* staging = nullptr;
std::vector<uint8_t> fifo;
size_t planeBegin = 0;
std::array<uint8_t, 7920> scratch;
std::array<uint8_t, 52272> frame;
uint8_t pixel(unsigned row, unsigned col) { return uint8_t(row * 19 + col * 31 + (row >> 3)); }

void event(const char* name) {
  std::printf(
      "%s cs=%u irq=%u cmd=%u refresh=%u commands=%u spi=%u launches=%u bytes=%zu prefix=%zu mask=%u polls=%u us=%llu "
      "elapsed=%llu edges=%u logs=%u disables=%u enables=%u paints=%u updates=%u gray=%u rejected=%u polled=%u\n",
      name, cs, irq, cmd, refreshes, commands, spiBytes, launches, fifo.size(), fifo.size() - planeBegin, mask, polls,
      (unsigned long long)now, (unsigned long long)(now - pollStart), raised, terminalLogs, disables, enables, paints,
      updates, gray, rejected, polledTails);
  std::fflush(stdout);
}
bool targeted() {
  if (!armed || marked) return false;
  if (position == "gray")
    return gray && planeBegin == 2 * frame.size() + scratch.size() && cmd == 0x10 && refreshes == 1 &&
           fifo.size() - planeBegin == (fault == "usr" ? 0 : 64);
  return !gray && cmd == (position == "later" ? 0x10 : 0x13) && refreshes == unsigned(position == "later") &&
         fifo.size() - planeBegin == 4752;
}
void mark(unsigned bit) {
  for (size_t i = 0; i < fifo.size(); i++) {
    unsigned row;
    if (i < 2 * frame.size())
      row = 527 - (i % frame.size()) / 99;
    else {
      auto offset = i - 2 * frame.size();
      row = unsigned(offset / scratch.size()) * 80 + 79 - (offset % scratch.size()) / 99;
    }
    assert(fifo[i] == pixel(row, i % 99));
  }
  marked = true;
  mask = bit;
  event("boundary");
}
}  // namespace
void* operator new(size_t n, const std::nothrow_t&) noexcept {
  if (ownerRefuse) {
    assert(n == sizeof(X3BandTransfer));
    ++ownerFailures;
    return nullptr;
  }
  try {
    return ::operator new(n);
  } catch (...) {
    return nullptr;
  }
}
void* heap_caps_malloc(size_t n, unsigned caps) {
  assert(n == 7920 && caps == 3 && !staging);
  ++allocs;
  return staging = fault == "allocation" ? nullptr : std::malloc(n);
}
void heap_caps_free(void* p) {
  if (p) {
    assert(p == staging);
    std::free(p);
    staging = nullptr;
    ++frees;
  }
}
int esp_intr_alloc(int, int, void (*fn)(void*), void* ctx, intr_handle_t* out) {
  assert(!registered && staging);
  ++regs;
  if (fault == "registration") return 1;
  completion = fn;
  *out = owner = ctx;
  registered = true;
  return 0;
}
int esp_intr_free(intr_handle_t h) {
  assert(registered && h == owner);
  registered = false;
  ++unregs;
  return 0;
}
int esp_intr_enable(intr_handle_t h) {
  assert(registered && h == owner);
  ++enables;
  if (enables == 1) firstSubmission = now;
  if (fault == "reject" &&
      (position == "gray" ? gray && fifo.size() == 2 * frame.size() + scratch.size() : enables == 2)) {
    ++rejected;
    return 1;
  }
  return 0;
}
int esp_intr_disable(intr_handle_t h) {
  assert(registered && h == owner);
  if (!disables) firstDisable = now;
  ++disables;
  return 0;
}
int esp_rom_printf(const char* msg, ...) {
  assert(std::string_view(msg).find("presentation invalidated") != std::string_view::npos);
  ++terminalLogs;
  event("isolated");
  if (control == "reenable-irq") GPSPI2.dma_int_ena.trans_done = 1;
  return 0;
}
void UpdateBit::operator=(unsigned v) {
  assert(v == 1);
  if ((fault == "update" || fault == "brief-update") && targeted()) mark(SPI_UPDATE);
}
UpdateBit::operator unsigned() const {
  if (mask == SPI_UPDATE) ++updates;
  return mask == SPI_UPDATE;
}
void StartBit::operator=(unsigned v) {
  assert(v == 1 && cs == 0 && dc == 1);
  auto p = reinterpret_cast<const uint8_t*>(GPSPI2.data_buf);
  auto n = (GPSPI2.ms_dlen.ms_data_bitlen + 1) / 8;
  assert(n > 0 && n <= 64);
  bool stop = (fault == "usr" || fault == "brief-usr") && targeted();
  if (n == 35) ++polledTails;
  ++launches;
  fifo.insert(fifo.end(), p, p + n);
  spiBytes += n;
  if (marked && !recovered && !stop) event("extra-launch");
  if (stop) mark(SPI_USR);
}
StatusWord::operator unsigned() const {
  if (mask) {
    if (!polls) {
      pollStart = now;
      event("poll");
    }
    ++polls;
    if (fault.starts_with("brief-") && now - pollStart >= 1001000) {
      mask = 0;
      recovered = true;
      event("recovered");
    }
  }
  return mask;
}
void IrqEnable::operator=(unsigned v) {
  if (marked && control == "irq" && !v) return;
  const bool changed = irq != v;
  irq = v;
  if (marked && !recovered && changed) event(v ? "enabled" : "masked");
}
unsigned long millis() { return now / 1000; }
unsigned long micros() {
  const auto result = now;
  now += 1000;
  return result;
}
void delayMicroseconds(unsigned us) { now += us; }
void delay(unsigned long ms) {
  now += ms * 1000;
  if (registered && irq && !mask && fault != "delay") completion(owner);
}
void digitalWrite(int pin, int v) {
  if (pin == 4) {
    dc = v;
    return;
  }
  if (pin != 3) return;
  if (marked && control == "cs" && v) return;
  const bool changed = cs != unsigned(v);
  cs = v;
  if (marked && !recovered && changed) {
    if (v) ++raised;
    event(v ? "raised" : "lowered");
    if (v && control == "reselect") digitalWrite(pin, LOW);
  }
}
int digitalRead(int) { return HIGH; }
void gpio_hold_dis(int) {}
extern "C" void freeink_board_epd_power(bool) {}
extern "C" void freeink_board_epd_reset(bool) {}
SemaphoreHandle_t xSemaphoreCreateBinary() {
  static int token;
  return &token;
}
int xSemaphoreTake(SemaphoreHandle_t, unsigned ms) {
  now += ms * 1000;
  return 0;
}
void xSemaphoreGiveFromISR(SemaphoreHandle_t, int*) {}
uint8_t Peripheral::transfer(uint8_t v) {
  assert(!cs);
  ++spiBytes;
  if (marked && !recovered) event("extra-transfer");
  if (!dc) {
    cmd = v;
    ++commands;
    if (v == 0x12) ++refreshes;
    if (v == 0x10 || v == 0x13) planeBegin = fifo.size();
  }
  return v;
}
void Peripheral::writeBytes(const uint8_t*, uint16_t n) {
  assert(!cs);
  spiBytes += n;
  if (marked && !recovered) event("extra-write");
}
struct Context {
  RustPanelDriver& driver;
  EpdBus& bus;
  EpdBus& other;
};
uint32_t paint(void* ptr, uint8_t* data, uint16_t y, uint16_t rows) {
  ++paints;
  auto& c = *static_cast<Context*>(ptr);
  if (fault == "source" && paints == 2) {
    assert(!cs && irq && fifo.size() == 64);
    mark(0);
    c.driver.abandonResidentText(control == "lookup" ? c.other : c.bus);
    event("unexpected-return");
    return XP_DISPLAY_INVALID;
  }
  for (unsigned r = 0; r < rows; r++)
    for (unsigned x = 0; x < 99; x++) data[r * 99 + x] = pixel(y + r, x);
  return 0;
}
void verifyPlane(size_t begin, unsigned y, unsigned rows) {
  assert(fifo.size() >= begin + rows * 99);
  for (unsigned i = 0; i < rows * 99; i++) assert(fifo[begin + i] == pixel(y + rows - 1 - i / 99, i % 99));
}
int main(int argc, char** argv) {
  assert(argc == 4);
  fault = argv[1];
  position = argv[2];
  control = argv[3];
  alignas(8) std::array<uint8_t, XP_DISPLAY_UC8253_X3_STATE_BYTES> state{};
  RustPanelDriver driver(XP_DISPLAY_UC8253_X3, state.data(), state.size(), 0, nullptr, 0);
  EpdBus bus, other;
  bus.begin({1, 2, 3, 4, 5, 6}, 16000000, BusyPolarity::X3TwoPhase);
  Context ctx{driver, bus, other};
  XpDisplaySource source{sizeof(source), &ctx, scratch.data(), 7920, 80, 792, paint};
  if (fault == "owner") {
    ownerRefuse = true;
    assert(!driver.setResidentTextSource(bus, &source));
    ownerRefuse = false;
    assert(ownerFailures == 1 && !allocs && !regs && !commands && !launches);
  }
  assert(driver.setResidentTextSource(bus, &source));
  assert(!driver.setResidentTextSource(bus, &source));
  driver.abandonResidentText(other);
  driver.skipInitialResync();
  armed = true;
  driver.displayGrayscaleBase(bus, frame.data(), RefreshMode::Fast, false);
  assert(refreshes == 1 && fifo.size() == 2 * frame.size());
  verifyPlane(0, 0, 528);
  verifyPlane(frame.size(), 0, 528);
  for (unsigned r = 0; r < 80; r++)
    for (unsigned x = 0; x < 99; x++) scratch[r * 99 + x] = pixel(r, x);
  gray = true;
  const auto before = fifo.size();
  driver.writeGrayscalePlaneStrip(bus, GrayPlane::Lsb, scratch.data(), 0, 80);
  for (unsigned r = 0; r < 80; r++)
    for (unsigned x = 0; x < 99; x++) scratch[r * 99 + x] = pixel(80 + r, x);
  driver.writeGrayscalePlaneStrip(bus, GrayPlane::Lsb, scratch.data(), 80, 80);
  if (fault == "cancel") {
    auto count = fifo.size();
    driver.abortPostRefresh();
    assert(count == fifo.size() && !cs && cmd == 0x10);
  }
  if (control == "drain") {
    event("consumer");
    return 0;
  }
  assert(driver.setResidentTextSource(bus, nullptr));
  event("consumer");
  verifyPlane(before, 0, 80);
  verifyPlane(before + 7920, 80, 80);
  assert(fifo.size() == before + 15840 && cs && cmd == 0x92 && !irq && !registered && !staging);
  assert(allocs == 1 && frees == unsigned(fault != "allocation") && regs == unsigned(fault != "allocation") &&
         unregs == unsigned(fault != "allocation" && fault != "registration"));
  if (fault == "delay") assert(disables == 16 && firstDisable - firstSubmission == 200000);
  if (fault.starts_with("brief-")) assert(recovered && polls == 1002);
  if (fault == "reject") assert(rejected == 1 && polledTails == 80);
  if (fault == "allocation" || fault == "registration") assert(polledTails == 1216 && !enables);
  driver.abandonResidentText(bus);
  fault = "reattach";
  assert(driver.setResidentTextSource(bus, &source) && registered);
  assert(driver.setResidentTextSource(bus, nullptr) && !registered && !staging);
  event("complete");
}
