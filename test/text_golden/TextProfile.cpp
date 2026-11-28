#include "TextProfile.h"

// The font host has a small BoardConfig stub. Keep SDK profile constants in their own namespace.
#define BoardConfig DeviceProfiles
#include <BoardConfig.h>
#undef BoardConfig

void visitTextProfiles(void (*visit)(TextProfile)) {
  using namespace DeviceProfiles;
  for (const auto* board : {&XTEINK_X3, &XTEINK_X3_UC8279, &XTEINK_X4, &STICKY, &XTEINK_X4_PRO, &XTEINK_X4_CLASSIC,
                            &METALIO_EINK4, &PAPER_MONO, &EEGO_A4, &PICCO}) {
    const auto& bezel = board->viewableInsets;
    visit({board->name, board->displayWidth, board->displayHeight, board->touch.controller != TouchController::None,
           bezel.top, bezel.right, bezel.bottom, bezel.left, board->headerOffsetY, board->cornerRadius,
           board->bottomCornerRadius, board->statusBarOffsetY});
  }
}
