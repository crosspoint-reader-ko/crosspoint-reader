// Host-side observer for the X4 Pro's blocking 800 x 480 monochrome display call.
#include <glib.h>
#include <qemu-plugin.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

QEMU_PLUGIN_EXPORT int qemu_plugin_version = QEMU_PLUGIN_VERSION;
enum { frame_bytes = 800 * 480 / 8 };
static uint64_t call_pc;
static FILE* output;
static struct qemu_plugin_register* regs[3];
static GByteArray* scratch;
static uint8_t frame[2 + frame_bytes];
static gboolean pending;

static void cpu_init(unsigned int cpu, void* unused) {
  g_autoptr(GArray) available = qemu_plugin_get_registers();
  const char* names[] = {"a12", "a14", "a15"};
  for (guint i = 0; i < available->len; i++) {
    qemu_plugin_reg_descriptor* desc = &g_array_index(available, qemu_plugin_reg_descriptor, i);
    for (size_t j = 0; j < G_N_ELEMENTS(names); j++) {
      if (!strcmp(desc->name, names[j])) regs[j] = desc->handle;
    }
  }
}

static uint32_t argument(unsigned int index) {
  uint32_t value;
  g_byte_array_set_size(scratch, 0);
  if (!regs[index] || !qemu_plugin_read_register(regs[index], scratch) || scratch->len != sizeof(value)) {
    g_error("missing display argument %u", index);
  }
  memcpy(&value, scratch->data, sizeof(value));
  return GUINT32_FROM_LE(value);
}

static void before_display(unsigned int cpu, void* unused) {
  uint32_t address = argument(0);
  uint32_t mode = argument(1);
  uint32_t off = argument(2);
  if (!address || mode > 255 || off > 1) g_error("invalid driver arguments");
  frame[0] = mode;
  frame[1] = off;
  for (unsigned int offset = 0; offset < frame_bytes;) {
    unsigned int size = MIN(4096 - ((address + offset) & 4095), frame_bytes - offset);
    g_byte_array_set_size(scratch, 0);
    if (!qemu_plugin_read_memory_vaddr(address + offset, scratch, size) || scratch->len != size) {
      g_error("unreadable driver buffer at byte %u", offset);
    }
    memcpy(frame + 2 + offset, scratch->data, size);
    offset += size;
  }
  pending = TRUE;
}

static void after_display(unsigned int cpu, void* unused) {
  // A window overflow may retry callx8. Emit only after the driver returned.
  if (!pending || fwrite(frame, 1, sizeof(frame), output) != sizeof(frame) || fflush(output)) {
    g_error("missing or incomplete display capture");
  }
  pending = FALSE;
}

static void translate(struct qemu_plugin_tb* tb, void* unused) {
  for (size_t i = 0; i < qemu_plugin_tb_n_insns(tb); i++) {
    struct qemu_plugin_insn* insn = qemu_plugin_tb_get_insn(tb, i);
    uint64_t pc = qemu_plugin_insn_vaddr(insn);
    if (pc == call_pc || pc == call_pc + 3) {
      qemu_plugin_register_vcpu_insn_exec_cb(insn, pc == call_pc ? before_display : after_display,
                                             QEMU_PLUGIN_CB_R_REGS, NULL);
    }
  }
}

QEMU_PLUGIN_EXPORT int qemu_plugin_install(qemu_plugin_id_t id, const qemu_info_t* info, int argc, char** argv) {
  if (argc != 2 || strncmp(argv[0], "call=", 5) || strncmp(argv[1], "out=", 4)) return -1;
  char* end;
  call_pc = g_ascii_strtoull(argv[0] + 5, &end, 16);
  if (*end || !call_pc || !(output = fopen(argv[1] + 4, "wbx"))) return -1;
  scratch = g_byte_array_new();
  qemu_plugin_register_vcpu_init_cb(id, cpu_init, NULL);
  qemu_plugin_register_vcpu_tb_trans_cb(id, translate, NULL);
  return 0;
}
