#pragma once
#include <cstdint>
struct UpdateBit {
  void operator=(unsigned);
  operator unsigned() const;
};
struct StartBit {
  void operator=(unsigned);
};
struct StatusWord {
  operator unsigned() const;
};
struct IrqEnable {
  void operator=(unsigned);
};
struct Device {
  struct {
    UpdateBit update;
    StartBit usr;
    StatusWord val;
  } cmd;
  struct {
    IrqEnable trans_done;
  } dma_int_ena;
  struct {
    unsigned trans_done;
  } dma_int_clr;
  struct {
    unsigned ms_data_bitlen;
  } ms_dlen;
  uint32_t data_buf[16];
};
inline Device GPSPI2;
