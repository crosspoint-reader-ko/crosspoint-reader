/* X3 single-vCPU passive instruction observer. */
#include <glib.h>
#include <inttypes.h>
#include <qemu-plugin.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
QEMU_PLUGIN_EXPORT int qemu_plugin_version = QEMU_PLUGIN_VERSION;
enum {
  UPDATE,
  BOOT,
  DIALOG,
  DISPLAY,
  IRQ,
  IRET,
  TCB,
  BOOT_CALL,
  BOOT_RESULT,
  UI_CALL,
  UI_RESULT,
  BOOT_BEGIN,
  UI_BEGIN,
  BOOT_ENTRY,
  UI_ENTRY,
  PC_COUNT
};
static uint32_t pc[PC_COUNT], task, caller;
static unsigned irq_depth;
static uint64_t subtotal, resumed;
static int on_task;
static FILE* out;
static GByteArray* buf;
static struct qemu_plugin_register* regs_by_index[4];
static qemu_plugin_u64 counter;
static uint32_t current(void) {
  if (!qemu_plugin_read_memory_vaddr(pc[TCB], buf, 4)) abort();
  uint32_t v;
  memcpy(&v, buf->data, 4);
  return v;
}
static uint32_t reg(unsigned index) {
  static const char* names[] = {"ra", "a0", "a1", "a2"};
  static const char* aliases[] = {"x1", "x10", "x11", "x12"};
  if (!regs_by_index[index]) {
    GArray* regs = qemu_plugin_get_registers();
    for (unsigned j = 0; j < regs->len; j++) {
      qemu_plugin_reg_descriptor* r = &g_array_index(regs, qemu_plugin_reg_descriptor, j);
      if (!strcmp(r->name, names[index]) || !strcmp(r->name, aliases[index])) regs_by_index[index] = r->handle;
    }
    g_array_free(regs, TRUE);
  }
  g_byte_array_set_size(buf, 0);
  if (!regs_by_index[index] || !qemu_plugin_read_register(regs_by_index[index], buf) || buf->len != 4) abort();
  uint32_t value;
  memcpy(&value, buf->data, 4);
  return value;
}
static void logpoint(const char* kind, uint64_t n) {
  fprintf(out, "%lld %s %08x %08x %llu\n", (long long)g_get_real_time(), kind, task, caller, (unsigned long long)n);
}
static void event(unsigned cpu, void* u) {
  unsigned k = GPOINTER_TO_UINT(u);
  uint64_t n = qemu_plugin_u64_get(counter, cpu);
  if (k == IRQ) {
    if (!irq_depth++ && on_task) {
      subtotal += n - resumed;
      on_task = 0;
    }
  } else if (k == IRET) {
    if (irq_depth && !--irq_depth && caller && current() == task) {
      resumed = n + 1;
      on_task = 1;
    }
  } else if (k >= BOOT_CALL) {
    uint32_t tid = current();
    // Every comparison PC is recorded, including unexpected unattributed executions.
    if (!on_task || tid != task) abort();
    if (k == BOOT_ENTRY || k == UI_ENTRY) {
      logpoint("band_call", k);
    } else if (k == BOOT_BEGIN || k == UI_BEGIN) {
      logpoint("band_begin", k);
    } else if (k == BOOT_CALL || k == UI_CALL) {
      uint32_t scratch = reg(1), reference = reg(2), length = reg(3);
      fprintf(out, "%lld cmp_call %08x %08x %u %u %u %u\n", (long long)g_get_real_time(), tid, caller, k, scratch,
              reference, length);
    } else {
      fprintf(out, "%lld cmp_result %08x %08x %u %u\n", (long long)g_get_real_time(), tid, caller, k - 1, reg(1));
    }
  } else if (k == DISPLAY) {
    if (on_task) logpoint("display", subtotal + n - resumed);
  } else if (!caller) {
    task = current();
    caller = reg(0);
    subtotal = 0;
    resumed = n;
    on_task = 1;
    logpoint(k == UPDATE ? "update" : k == BOOT ? "boot" : "dialog", 0);
  }
}
static void block(unsigned cpu, void* u) {
  if (caller && caller == GPOINTER_TO_UINT(u) && on_task && current() == task) {
    logpoint("return", subtotal + qemu_plugin_u64_get(counter, cpu) - resumed);
    caller = 0;
    on_task = 0;
  }
}
static void translate(struct qemu_plugin_tb* tb, void* u) {
  qemu_plugin_register_vcpu_tb_exec_cb(tb, block, QEMU_PLUGIN_CB_NO_REGS,
                                       GUINT_TO_POINTER((unsigned)qemu_plugin_tb_vaddr(tb)));
  for (size_t j = 0; j < qemu_plugin_tb_n_insns(tb); j++) {
    struct qemu_plugin_insn* i = qemu_plugin_tb_get_insn(tb, j);
    uint64_t a = qemu_plugin_insn_vaddr(i);
    for (unsigned k = 0; k < PC_COUNT; k++)
      if (k != TCB && pc[k] && a == pc[k])
        qemu_plugin_register_vcpu_insn_exec_cb(i, event, QEMU_PLUGIN_CB_R_REGS, GUINT_TO_POINTER(k));
    qemu_plugin_register_vcpu_insn_exec_inline_per_vcpu(i, QEMU_PLUGIN_INLINE_ADD_U64, counter, 1);
  }
}
static void finish(void* unused) {
  if (fputs("END\n", out) == EOF || fclose(out)) abort();
}
QEMU_PLUGIN_EXPORT int qemu_plugin_install(qemu_plugin_id_t id, const qemu_info_t* info, int argc, char** argv) {
  if (argc != PC_COUNT + 1) return -1;
  if (strncmp(argv[0], "out=", 4)) return -1;
  out = fopen(argv[0] + 4, "w");
  if (!out) return -1;
  setvbuf(out, NULL, _IOLBF, 0);
  for (int k = 0; k < PC_COUNT; k++) {
    const char* value = strchr(argv[k + 1], '=');
    if (!value) return -1;
    pc[k] = strtoul(value + 1, NULL, 16);
  }
  buf = g_byte_array_new();
  counter = qemu_plugin_scoreboard_u64(qemu_plugin_scoreboard_new(8));
  qemu_plugin_register_vcpu_tb_trans_cb(id, translate, NULL);
  qemu_plugin_register_atexit_cb(id, finish, NULL);
  return 0;
}
