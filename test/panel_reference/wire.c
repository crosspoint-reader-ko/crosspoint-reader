// X3 UC8253, ESP32-C3 SPI2 FIFO. Each record is one GPIO21 CS-low interval.
#include <glib.h>
#include <qemu-plugin.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

QEMU_PLUGIN_EXPORT int qemu_plugin_version = QEMU_PLUGIN_VERSION;
// SPI2 MOSI_DLEN holds the transfer length minus one. USR launches the FIFO.
enum {
  GPIO_OUT = 0x60004004,
  GPIO_SET = 0x60004008,
  GPIO_CLEAR = 0x6000400c,
  SPI_CMD = 0x60024000,
  SPI_DLEN = 0x6002401c,
  SPI_DMA_CONF = 0x60024030,
  SPI_FIFO_FIRST = 0x60024098,
  SPI_FIFO_LAST = 0x600240d4,
  PANEL_CS = 1u << 21,
  PANEL_DC = 1u << 4,
  SD_CS = 1u << 12,
};
static FILE* trace;
static GChecksum* digest;
static uint32_t gpio = UINT32_MAX, fifo[16], bits, dma;
static unsigned length;
static GString* commands;
static gboolean active;

static void transfer(void) {
  if (dma || bits == 0 || bits > 512 || bits % 8 || !(gpio & SD_CS)) {
    fputs("INVALID unsupported SPI transfer\n", trace);
    fflush(trace);
    abort();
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

static void store(unsigned cpu, qemu_plugin_meminfo_t info, uint64_t addr, void* arg) {
  if (addr < GPIO_OUT || addr > SPI_FIFO_LAST) return;
  uint32_t v = qemu_plugin_mem_get_value(info).data.u32;
  switch (addr) {
    case GPIO_OUT:
      gpio = v;
      break;
    case GPIO_SET:
      gpio |= v;
      break;
    case GPIO_CLEAR:
      gpio &= ~v;
      break;
    case SPI_DLEN:
      bits = 1 + (v & 0x3ffff);
      return;
    case SPI_DMA_CONF:
      dma = (v >> 28) & 1;
      return;
    case SPI_CMD:
      if (active && (v & (1u << 24))) transfer();
      return;
    default:
      if (addr >= SPI_FIFO_FIRST && addr <= SPI_FIFO_LAST && !(addr % 4)) fifo[(addr - SPI_FIFO_FIRST) / 4] = v;
      return;
  }
  gboolean selected = !(gpio & PANEL_CS);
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
  gpio = UINT32_MAX;
  bits = dma = 0;
  memset(fifo, 0, sizeof(fifo));
  fprintf(trace, "RESET %" G_GINT64_FORMAT "\n", g_get_real_time());
}

static void translate(struct qemu_plugin_tb* tb, void* arg) {
  for (size_t i = 0; i < qemu_plugin_tb_n_insns(tb); ++i) {
    struct qemu_plugin_insn* insn = qemu_plugin_tb_get_insn(tb, i);
    if (qemu_plugin_insn_vaddr(insn) == 0x40000000)
      qemu_plugin_register_vcpu_insn_exec_cb(insn, reset, QEMU_PLUGIN_CB_NO_REGS, NULL);
    qemu_plugin_register_vcpu_mem_cb(insn, store, QEMU_PLUGIN_CB_NO_REGS, QEMU_PLUGIN_MEM_W, NULL);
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
  commands = g_string_new(NULL);
  digest = g_checksum_new(G_CHECKSUM_SHA256);
  qemu_plugin_register_vcpu_tb_trans_cb(id, translate, NULL);
  qemu_plugin_register_atexit_cb(id, finish, NULL);
  return 0;
}
