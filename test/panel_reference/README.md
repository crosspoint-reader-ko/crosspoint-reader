# X3 UC8253 panel reference

The host tests compare pixels. The emulator tests compare every SPI2 FIFO byte inside each panel chip-select interval and track guest allocations across resets. All seven scripts use synthetic public assets, a fresh card, the X3 profile and a fixed RTC.

## Host paint differential

Give `checkBandPaint` the bytes from an independent full paint, native panel height, byte stride, initial background byte and a callback taking `(pixels, nativeRow, rowCount)`. Keep the presentation and its resources alive throughout the call. The callback binds those rows and calls the production painter. The helper checks every byte against its native full-frame offset on every visit. It paints forward and backward with heights 16, 37, height minus one, and full height. This repeats every band, leaves a one-row tail and checks a full guard row on either side. The guard patterns change on the reverse pass.

| Paint covered | CTest | Scope |
| --- | --- | --- |
| Keyboard | keyboard_strip_target | 48 layout, orientation and mode combinations plus the existing long-field corpus. Uses the existing keyboard oracle's SDK painter and frozen row/text expansion. |
| Full-screen message and blank sleep | UiSceneTarget | Built-in and public SD fonts, four orientations, production message commands and boot blank scene. The mixed-resource scene also checks the text/geometry bridge. |
| Reader status, page errors and loading popup | ReaderStatusPixels, ReaderErrorPixels, ReaderPopupPixels | Frozen facts and backing raster. Popup coverage is the overlay draw itself. |
| EPUB page | PageGolden | First sample page under the default buffered matrix. The optional decoded-image lane compares all frozen page fixtures, three planes, four orientations, ordinary and absolute gray. |
| Mono XTC and gray XTH page pixels | boot_ui_abi | Both encodings, all four orientations and all three gray passes at the same ABI used by the reader. |

Whole activities still needing a replayable paint entry on this base include the following groups.

- **Boot splash, default sleep logo and quick-resume moon.** The native bitmap resource calls `GfxRenderer::drawImage`, which passes the image straight to the display. The SDK writes its own framebuffer. The text-golden display stub discards this call, so it cannot certify a logo. See `src/activities/boot_sleep/BootUiActivity.cpp:65`, `lib/GfxRenderer/GfxRenderer.cpp:1001`, `freeink-sdk/libs/display/FreeInkDisplay/src/FreeInkDisplay.cpp:314` and `test/text_golden/stubs/HalDisplay.h`.
- **Home, library, file browser, catalog, settings, crash and network screens.** Lists need their selected rows, labels and covers pinned. Shared headers sample battery and USB state during painting. Several entry paths also publish hit regions or refresh. See `rust/crates/xp-ui/src/home/view.rs`, `src/components/themes/BaseTheme.cpp:326` and `src/activities/RustActivityAdapter.cpp`.
- **Menus, toolbar, confirmation and other popups, dictionary and selection.** Their composed result depends on parent pixels, overlay state or theme footer resources. The toolbar stores a full B/W backup in chunks. See `lib/GfxRenderer/GfxRenderer.cpp:1879` and `src/activities/reader/RustEpubResources.cpp:192`.
- **Book open and turns, standalone image viewer, chapter building, custom/cover sleep, wake restore and File Transfer.** Their entries perform I/O, choose resources, update progress or transmit planes. Replay coverage here applies to the prepared page and status, while the emulator covers the activity transitions. See `src/activities/reader/XtcReaderActivity.cpp:20`, `rust/crates/xp-ui/src/reader/render.rs` and `src/activities/boot_sleep/SleepActivity.cpp:629`.

Run the fast checks in the usual host build:

```sh
ctest --test-dir build/test --output-on-failure -R '^(PanelReferenceReaders|boot_ui_abi|UiSceneTarget|keyboard_strip_target|Reader(Status|Error|Popup)Pixels|PageGolden)$'
```

The slower decoded-image check runs 76 schedules. It tests 18 public EPUBs and one synthetic fixture in four configurations each. The decoded-image comparison uses the full paint from the same executable as the pixel reference.

```sh
cmake -S test/page_golden -B build/reference-strips -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DSTRIP_SPIKE=ON -DSTRIP_IMAGES=ON -DDECODER_SOURCE_DIR="$PWD/.pio/libdeps/default"
cmake --build build/reference-strips --target PageGolden
ctest --test-dir build/reference-strips --output-on-failure -R '^PageGolden$'
```

## Emulator capture and comparison

Use the eink-qemu CLI, its matching plugin headers and build, GLib, the emulator's `contrib/plugins/libheaptrace`, and the RISC-V addr2line from the firmware toolchain. Build the observer once. On macOS:

```sh
ref=test/panel_reference
cc -shared -undefined dynamic_lookup -I"$QEMU_SRC/include/plugins" \
  $(pkg-config --cflags --libs glib-2.0) "$ref/wire.c" -o /tmp/x3-wire.dylib
```

On Linux use `-shared -fPIC` and a `.so` extension. Supply the CLI's firmware directory (flash images plus the matching ELF). From the firmware root:

```sh
for scenario in settings-popup keyboard reader toolbar image sleep file-transfer; do
  python3 "$ref/run.py" "$scenario" --cli "$EINK_CLI" --qemu "$QEMU_SRC/build" \
    --firmware "$FW" --wire-plugin /tmp/x3-wire.dylib \
    --heap-plugin "$QEMU_SRC/build/contrib/plugins/libheaptrace.dylib" \
    --addr2line "$HOME/.platformio/packages/toolchain-riscv32-esp/bin/riscv32-esp-elf-addr2line" \
    --out "$RUN/$scenario" || exit 1
done
```

Use a fresh output directory per run. To check an existing capture, pass `--check-only` with the scenario, output directory, firmware and addr2line. The script checks the reached activities, controller refresh count, reset count, allocation inventory, and exact CS records. `allocations.json` lists the block address, requested bytes, symbolized call stack, reset epoch and allocation/free event numbers. Pass `--permanent 0` to require zero surviving large allocations per boot after the X3 conversion.

The golden firmware is the ordinary `default` build of reader `5caf54ee9`, SDK `50ba72b70d7556563bb869f2b1cf0714b244c8f6`. Its compiled version string is `2.0.0-dev-serialx/fbf-1-reference-5caf54ee9`. Pin this string for paired measurements: it appears on the boot splash and in Settings. Each golden includes those pixels. To regenerate the reference, build `pio run -e default` at that revision with the reference branch name. To test another branch, put the following two lines in an absolute-path header outside the source tree and add `-include /absolute/path/to/banner.h` to that build's existing flags. This freezes the visible input while the comparator still checks every byte.

```c
#undef CROSSPOINT_VERSION
#define CROSSPOINT_VERSION "2.0.0-dev-serialx/fbf-1-reference-5caf54ee9"
```
 Firmware SHA-256 is `c86a12167e8bfd4637d311986a5f7efd772ce1ee465b0f7e26c91164604c1f2a`. CLI 0.9.1-133cc530 SHA-256 is `af12104e0fcd1c9ee22fd7e1db5c9085cde212f50843975cbcb5973a15fa91f7`. The QEMU executable used here has SHA-256 `7b3d85928d792b1a64adcd550f378a34297c2b30516fb7b50586872ee058bad9`.

| Script | Reached in the emulator | CS frames | Refresh triggers |
| --- | --- | ---: | ---: |
| settings-popup | Boot, Home navigation, Settings, sleep picker | 151 | 9 |
| keyboard | Connectivity, KOReader settings, text keyboard | 235 | 16 |
| reader | Boot to Home, file browser, cold open, turns 1–12, reader menu, return to Home, warm open at page 12 | 1,686 | 48 |
| toolbar | Toolbar open and dismissal over a reader page | 360 | 14 |
| image | Cold EPUB page with a decoded 96 × 128 PNG | 249 | 11 |
| sleep | Sleep paint, deep sleep, new boot and wake to Home | 236 | 12 |
| file-transfer | Access-point mode and running File Transfer server | 163 | 10 |

The baseline has one 52,272-byte framebuffer per boot. The toolbar backup consists of six 8,000-byte blocks and one 4,272-byte tail. Dismissing it frees all seven. The PNG decoder allocates and frees 32,768 bytes. The heap check reports every request of at least 26,136 bytes, and additionally tracks smaller blocks with the known backup owner. Sleep ends the first framebuffer lifetime at reset. All named scenarios were reachable. Glass appearance and real wake hardware require a device.

Each wire record contains all command bytes in that CS interval (hex, or a dash for none), byte count, and SHA-256 over ordered pairs of D/C value and transmitted byte. Empty intervals are significant. FIFO refill timing is outside the equality check. DMA, non-byte-aligned launches, simultaneous SD/panel selection and unfinished captures fail. RESET records separate boots. The raw reset timestamps align the heap plugin's clock to the wire observer. Packing removes only host timestamps.

```sh
python3 "$ref/reference.py" compare "$RUN/reader/wire.txt" "$REPEAT/reader/wire.txt"
python3 "$ref/reference.py" pack "$RUN/reader/wire.txt" "$ref/goldens/reader.txt.gz"
```

`PanelReferenceReaders` exercises split CS, commands, D/C changes, payload reordering, missing uploads, refresh count, allocation threshold, realloc, free and pointer reuse after reset. Emulator captures and the optional decoded-image lane run separately from fast CI.
