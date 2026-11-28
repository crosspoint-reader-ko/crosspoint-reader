#pragma once
#include <PanelDrivers.h>

#include <cstdint>
namespace BoardConfig {
enum class Board { XteinkX3, Sticky };
inline constexpr struct {
  uint16_t displayWidth, displayHeight;
  uint32_t displaySpiHz;
  Board board;
} ACTIVE{792, 528, 16000000, Board::XteinkX3};
inline bool isOnePage() { return false; }
}  // namespace BoardConfig
