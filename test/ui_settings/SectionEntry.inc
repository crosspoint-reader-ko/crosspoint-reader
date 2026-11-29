// Linked to the production section owner and Rust Application::install by test_section_entry.py.
static SettingsActivity* section;
static HalDisplay* panel;
static int updates;
static bool locked;
static bool published;
static bool earlyDraw;
static bool consumed;
static bool entered;
static bool failReservation;
static int exits;

extern "C" void navigation_lock() {
  assert(!locked);
  locked = true;
}

extern "C" void navigation_unlock() {
  assert(locked);
  locked = false;
}

// The shared push fixture calls this hook once at publication and once at entry.
extern "C" void child_observes_theme() {
  if (locked) {
    published = true;
    return;
  }
  assert(published && !entered);
  section->onEnter();
  entered = true;
}

bool beforeArenaReservation(uint16_t count) {
  assert(!earlyDraw && "ineligible draw tried to reserve commands");
  if (count != 48 || consumed) return false;
  assert(published && !locked && !section->commands && !section->listCount());
  earlyDraw = true;
  const auto before = panel->refreshes;
  section->render(RenderLock{});
  assert(panel->refreshes == before && !section->commands && !section->routingReady());
  earlyDraw = false;
  consumed = true;
  return failReservation;
}

void failedEntryExit() {
  assert(consumed && failReservation);
  ++exits;
}

void initialUpdate() {
  assert(consumed && !entered && updates == 0);
  assert(section->commandCapacity == 48 && section->listCount() > 0);
  assert(section->rowItems_.size() == static_cast<size_t>(section->listCount()));
  ++updates;
  // Consume the new request immediately, while the entry callback is still on the stack.
  const auto before = panel->refreshes;
  section->render(RenderLock{});
  assert(panel->refreshes == before + 1 && section->routingReady());
  assert(section->publishedHits.first_index == 0 && section->publishedHits.count > 0);
  assert(section->rowAt(0) && section->rowAt(0)->label);
}

extern "C" void test_push(void (*)());
void textGoldenGlyph(const EpdFontFamily&, uint32_t, int, int, EpdFontFamily::Style) {}
void textGoldenScaled(int, uint32_t, int, int, EpdFontFamily::Style) {}

int main() {
  HalDisplay display;
  panel = &display;
  GfxRenderer renderer(display);
  renderer.begin();
  static EpdFont regular(&ubuntu_10_regular);
  renderer.insertFont(UI_10_FONT_ID, EpdFontFamily(&regular));
  FontDecompressor decompressor;
  assert(decompressor.init());
  FontCacheManager cache(renderer.getFontMap(), renderer.getSdCardFonts(), renderer.getTtfFonts());
  cache.setFontDecompressor(&decompressor);
  renderer.setFontCacheManager(&cache);
  MappedInputManager input{renderer};
  for (int trial = 0; trial <= XP_UI_SETTINGS_SECTION_COUNT; ++trial) {
    const int index = trial % XP_UI_SETTINGS_SECTION_COUNT;
    failReservation = trial == XP_UI_SETTINGS_SECTION_COUNT;
    SettingsActivity owner(renderer, input, static_cast<SettingsSection>(index));
    section = &owner;
    consumed = entered = published = false;
    updates = 0;
    test_push([] {});
    assert(consumed && entered);
    if (failReservation) {
      const auto before = display.refreshes;
      owner.render(RenderLock{});
      assert(updates == 0 && exits == 1 && display.refreshes == before && !owner.commands);
      continue;
    }
    assert(updates == 1);
    owner.onExit();
  }
  puts("All six section pushes consumed an early draw and published initialized rows on their first eligible paint.");
}
