// X3 UC8253, ESP32-C3 SPI2 FIFO. Each record is one GPIO21 CS-low interval.
#include <glib.h>
#include <qemu-plugin.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

QEMU_PLUGIN_EXPORT int qemu_plugin_version = QEMU_PLUGIN_VERSION;
// SPI2 MOSI_DLEN holds the transfer length minus one. USR launches the FIFO.
enum {
  GPIO_OUT = 0x60004004,
  GPIO_SET = 0x60004008,
  GPIO_CLEAR = 0x6000400c,
  GPIO_ENABLE = 0x60004020,
  GPIO_ENABLE_SET = 0x60004024,
  GPIO_ENABLE_CLEAR = 0x60004028,
  SPI_CMD = 0x60024000,
  SPI_DLEN = 0x6002401c,
  SPI_DMA_CONF = 0x60024030,
  SPI_FIFO_FIRST = 0x60024098,
  SPI_FIFO_LAST = 0x600240d4,
  CMD_USR = 1u << 24,
  PANEL_CS = 1u << 21,
  PANEL_DC = 1u << 4,
  SD_CS = 1u << 12,
};
static FILE* trace;
static GChecksum* digest;
static uint32_t out, enable, fifo[16], bits, dma;
static unsigned length;
static GString* commands;
static GByteArray* cmd_value;
static gboolean active, pending, invalid;
static unsigned fresh_words;

static void reject(const char* reason) {
  fprintf(trace, "INVALID %s\n", reason);
  fflush(trace);
  invalid = TRUE;
}

// The ISR can refill or release CS before the guest polls CMD. Reading CMD on
// this model is side-effect free and USR clears only after SSI delivery.
static gboolean completed(const char* busy_reason) {
  if (!pending) return TRUE;
  if (qemu_plugin_read_memory_hwaddr(SPI_CMD, cmd_value, 4) != QEMU_PLUGIN_HWADDR_OPERATION_OK) {
    reject("cannot read SPI completion");
    return FALSE;
  }
  if (cmd_value->data[3] & (CMD_USR >> 24)) {
    if (busy_reason) reject(busy_reason);
    return FALSE;
  }
  pending = FALSE;
  return TRUE;
}

static void transfer(void) {
  uint32_t gpio = out | ~enable;
  if (dma || bits == 0 || bits > 512 || bits % 8 || !(gpio & SD_CS)) {
    reject("unsupported SPI transfer");
    return;
  }
  unsigned required = (1u << ((bits + 31) / 32)) - 1;
  if ((fresh_words & required) != required) {
    reject("stale FIFO word");
    return;
  }
  const uint8_t dc = (gpio & PANEL_DC) != 0;
  uint8_t tagged[128];
  for (unsigned i = 0; i < bits / 8; ++i) {
    tagged[2 * i] = dc;
    tagged[2 * i + 1] = fifo[i / 4] >> (8 * (i % 4));
    if (!dc) g_string_append_printf(commands, "%02x", tagged[2 * i + 1]);
  }
  g_checksum_update(digest, tagged, 2 * (bits / 8));
  length += bits / 8;
}

static void access_spi(unsigned cpu, qemu_plugin_meminfo_t info, uint64_t addr, void* arg) {
  if (invalid || addr < GPIO_OUT || addr >= SPI_FIFO_LAST + 4) return;
  // The polled path already supplies the result of the authoritative CMD read.
  if (!qemu_plugin_mem_is_store(info)) {
    if (addr == SPI_CMD && qemu_plugin_mem_size_shift(info) == 2 &&
        !(qemu_plugin_mem_get_value(info).data.u32 & CMD_USR)) {
      pending = FALSE;
    }
    return;
  }
  if (addr >= GPIO_ENABLE_CLEAR + 4 && addr < SPI_CMD) return;
  if (addr % 4 || qemu_plugin_mem_size_shift(info) != 2) {
    reject("unsupported MMIO write width");
    return;
  }
  uint32_t previous = out | ~enable;
  uint32_t v = qemu_plugin_mem_get_value(info).data.u32;
  switch (addr) {
    case GPIO_OUT:
      out = v;
      break;
    case GPIO_SET:
      out |= v;
      break;
    case GPIO_CLEAR:
      out &= ~v;
      break;
    case GPIO_ENABLE:
      enable = v;
      break;
    case GPIO_ENABLE_SET:
      enable |= v;
      break;
    case GPIO_ENABLE_CLEAR:
      enable &= ~v;
      break;
    case SPI_DLEN:
      bits = 1 + (v & 0x3ffff);
      return;
    case SPI_DMA_CONF:
      if (active && (v & (3u << 27)) != dma && !completed("DMA configuration changed during transfer")) return;
      dma = v & (3u << 27);
      return;
    case SPI_CMD:
      if (v & CMD_USR) {
        if (active && pending) {
          reject("launch before completion");
          return;
        }
        if (active) transfer();
        pending = TRUE;
        // GPSPI replaces transmitted FIFO bytes with received bytes on completion.
        fresh_words = 0;
      }
      return;
    default:
      if (addr >= SPI_FIFO_FIRST && addr <= SPI_FIFO_LAST) {
        unsigned word = (addr - SPI_FIFO_FIRST) / 4;
        fifo[word] = v;
        if (completed(active ? "FIFO refill before completion" : NULL)) fresh_words |= 1u << word;
      }
      return;
  }
  // The X3 GPIO model pulls disabled outputs high.
  uint32_t gpio = out | ~enable;
  gboolean selected = !(gpio & PANEL_CS);
  if ((selected || active) && ((gpio ^ previous) & (PANEL_CS | PANEL_DC | SD_CS)) &&
      !completed("GPIO changed before completion")) {
    return;
  }
  if (selected == active) return;
  active = selected;
  if (selected) {
    g_checksum_reset(digest);
    length = 0;
    g_string_truncate(commands, 0);
  } else {
    fprintf(trace, "%s %u %s\n", commands->len ? commands->str : "-", length, g_checksum_get_string(digest));
  }
}

static void reset(unsigned cpu, void* arg) {
  if (active) fputs("INCOMPLETE\n", trace);
  active = FALSE;
  out = enable = 0;
  pending = FALSE;
  bits = dma = fresh_words = 0;
  memset(fifo, 0, sizeof(fifo));
  fprintf(trace, "RESET %" G_GINT64_FORMAT "\n", g_get_real_time());
}

static void translate(struct qemu_plugin_tb* tb, void* arg) {
  for (size_t i = 0; i < qemu_plugin_tb_n_insns(tb); ++i) {
    struct qemu_plugin_insn* insn = qemu_plugin_tb_get_insn(tb, i);
    if (qemu_plugin_insn_vaddr(insn) == 0x40000000)
      qemu_plugin_register_vcpu_insn_exec_cb(insn, reset, QEMU_PLUGIN_CB_NO_REGS, NULL);
    qemu_plugin_register_vcpu_mem_cb(insn, access_spi, QEMU_PLUGIN_CB_NO_REGS, QEMU_PLUGIN_MEM_RW, NULL);
  }
}

static void finish(void* arg) {
  fputs(active ? "INCOMPLETE\n" : "END\n", trace);
  fclose(trace);
}

QEMU_PLUGIN_EXPORT int qemu_plugin_install(qemu_plugin_id_t id, const qemu_info_t* host, int argc, char** argv) {
  if (argc != 1 || strncmp(argv[0], "out=", 4)) return -1;
  trace = fopen(argv[0] + 4, "w");
  if (!trace) return -1;
  cmd_value = g_byte_array_sized_new(4);
  commands = g_string_new(NULL);
  digest = g_checksum_new(G_CHECKSUM_SHA256);
  qemu_plugin_register_vcpu_tb_trans_cb(id, translate, NULL);
  qemu_plugin_register_atexit_cb(id, finish, NULL);
  return 0;
}
