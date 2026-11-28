#include "PreparedScreenText.h"

#include <Logging.h>
#include <Memory.h>

#include "PreparedGfxTarget.h"

#if defined(XP_APP_TEST) || (defined(XP_FBF_COMPARE) && XP_FBF_COMPARE)

PreparedScreenText::PreparedScreenText(const GfxRenderer& renderer)
    : renderer(renderer), previous(renderer.preparedText) {
  renderer.preparedText = nullptr;
}

PreparedScreenText::~PreparedScreenText() {
  renderer.preparedText = previous;
  while (first) first.reset(first->next);
}

void PreparedScreenText::beginPreparation() {
  renderer.preparedText = this;
  phase = Phase::Preparing;
}

bool PreparedScreenText::beginBand() {
  if (phase != Phase::Ready) return false;
  renderer.preparedText = this;
  phase = Phase::Replaying;
  position = 0;
  current = first.get();
  return true;
}

bool PreparedScreenText::finishPass() {
  renderer.preparedText = nullptr;
  if (phase == Phase::Preparing || phase == Phase::Replaying) {
    const bool complete = phase == Phase::Preparing || position == count;
    phase = Phase::Ready;
    return complete;
  }
  phase = Phase::Failed;
  return false;
}

bool PreparedScreenText::replayNext(const GfxRenderer& renderer) {
  if (!replaying(renderer)) return false;
  renderer.preparedText->next();
  return true;
}

bool PreparedScreenText::replaying(const GfxRenderer& renderer) {
  return renderer.preparedText && renderer.preparedText->phase == Phase::Replaying;
}

bool PreparedScreenText::preparingOrReplaying(const GfxRenderer& renderer) { return renderer.preparedText != nullptr; }

freeink::ui::DrawTarget* PreparedScreenText::keyboardTarget(const GfxRenderer& renderer,
                                                            freeink::ui::DrawTarget& buffered, int small, int body) {
  auto* frame = renderer.preparedText;
  if (!frame) return &buffered;
  if (!frame->keyboard && frame->phase == Phase::Preparing) {
    frame->keyboard = makeUniqueNoThrow<PreparedGfxTarget>(renderer, small, body, 0, small);
    if (!frame->keyboard) {
      LOG_ERR("FBF", "Cannot allocate %zu keyboard text target bytes", sizeof(PreparedGfxTarget));
      frame->phase = Phase::Failed;
    }
  }
  return frame->keyboard.get();
}

bool PreparedScreenText::native(const GfxRenderer& renderer, int font, const char* text, int limit,
                                const PreparedUiLabel::NativeBox& box) {
  if (!preparingOrReplaying(renderer)) return false;
  auto& frame = *renderer.preparedText;
  if (auto* label = frame.next(); label && !label->prepareNative(renderer, font, text, limit, box))
    frame.phase = Phase::Failed;
  return true;
}

void PreparedScreenText::plain(int font, int x, int y, const char* text, bool black, EpdFontFamily::Style style,
                               bool rotated) {
  if (auto* label = next(); label && !label->preparePlain(font, x, y, text, black, style, rotated))
    phase = Phase::Failed;
}

bool PreparedScreenText::paint(const GfxRenderer& renderer, const XpUiCommand& command, const char* text,
                               bool clockwise) {
  if (!preparingOrReplaying(renderer)) return false;
  auto& frame = *renderer.preparedText;
  if (auto* label = frame.next(); label && !label->prepare(renderer, command, text, clockwise))
    frame.phase = Phase::Failed;
  return true;
}

PreparedUiLabel* PreparedScreenText::next() {
  if (phase == Phase::Failed) return nullptr;
  constexpr size_t capacity = std::extent_v<decltype(Block::labels)>;
  if (phase == Phase::Replaying) {
    if (position == count) {
      phase = Phase::Failed;
      return nullptr;
    }
    const size_t slot = position++ % capacity;
    current->labels[slot].draw(renderer);
    if (slot + 1 == capacity) current = current->next;
    return nullptr;
  }

  const size_t slot = count % capacity;
  if (!slot) {
    auto block = makeUniqueNoThrow<Block>();
    if (!block) {
      LOG_ERR("FBF", "Cannot allocate %zu label block bytes", sizeof(Block));
      phase = Phase::Failed;
      return nullptr;
    }
    auto* tail = block.get();
    if (current)
      current->next = block.release();
    else
      first = std::move(block);
    current = tail;
  }
  ++count;
  return &current->labels[slot];
}
#endif
