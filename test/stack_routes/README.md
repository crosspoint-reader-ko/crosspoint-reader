# Linked X3 stack audit

Build the ordinary X3 `default` firmware and compare its linked stack bounds with the pinned 5caf54ee9 unit base. Both the release and the diagnostic automatically select the corresponding simple-screen checks. The audit reads RISC-V instructions, DWARF call-frame information, linked callback tables and checked route specifications. It writes the protected-route table and all changed totals to `summary.json` under the output directory.

From the firmware checkout, with PlatformIO, Python 3.11 or later, and `patch` installed, run:

```sh
git submodule update --init --recursive
pio run -e default
export PATH="$HOME/.platformio/packages/toolchain-riscv32-esp/bin:$PATH"
python3 test/stack_routes/audit.py --elf .pio/build/default/firmware.elf --out build/stack-audit
```

An existing ordinary X3 default ELF can be supplied with `--elf`. Use `--tool-prefix /path/to/riscv32-esp-elf-` for a different toolchain installation. A successful run covers 3,838 routes and 585 sleep continuations. The integrated reference ELF is identified in `data/totals.json`. Compare the input ELF hash and route deltas recorded in the new summary. Only the qualification inputs in this directory and the firmware sources are needed.

The simple-screen comparison reads `data/simple-screen-base.json.gz` from this checkout. It contains the original route, sleep and matched-callback totals derived from the base ELF with SHA-256 `fd35edb216f6c273ff389b08f9da49eb13f72794c2e99f7e883424cafae734e4`. The runner checks the uncompressed input digest before comparing the live, linked candidate routes. A complete verdict for these screens is in `simple-screen-stack.json` beside the integrated `summary.json`. The `failures` array is empty on success. Inspect `inherited_excess` for unchanged routes already above their ceiling.

For a comparison-enabled ELF, use the same entry point with its path and a new output directory. Run `python3 test/stack_routes/test_screen_edges.py --audit build/compare-stack-audit` on that output to check eleven deliberate omissions. Run `python3 test/stack_routes/test_screen_reference.py` to check that a changed reference allowance is rejected.

## Maintaining the inputs

- The two compressed inputs in `data/` preserve the original route identities and callback attestations. Their uncompressed SHA-256 values are `2e80d63347eeb9d8f34e543ab460563cd57ded96ed50540db7e9eb18e7df77a8` for routes and `ce3cb32b1e9a0f49bcaf842fddf025f19f4ca9977b6cc78f73da656d53a37342` for attestations. The runner verifies both, generates the current routes from the ELF, and compares them with the replay of `x3-default.patch` and `x3-default-attestations.patch`.
- `data/sync-bindings.json` names the callback callers and targets. `bindings.py` checks the instruction or initializer that selects each one. The audit also resolves the font and bookmark prologues, dictionary leaves, download GET and progress callback, Control Center, clipping, inflater and cache cleanup. Keep the caller, call site, all legal targets, frames and before/after totals with any rebinding. A relink can change the instructions used to establish a binding.
- `x3-default-sleep-event.json` specifies the emitter and callback paths. The audit checks the linked tables and sums the emitter prefix and physical fatal continuation. The separate sleep route model follows returning and fatal paths through file I/O, image decoding and cache operations. `data/rom.json` and the two bounds files carry the qualified X3 ROM and exception limits. Requalify these when the silicon or toolchain assumptions change.
- `data/wifi.json` records the qualified physical suffix's member frames and outgoing call inventories. A difference requires a new bound. Each tracked route also has a reference total and task ceiling. A growing route with less than 800 B remaining fails the audit. Review any change to the protected family ceilings in `report.py`.

The output directory retains the disassembly, edge proofs, selected chains, sleep continuations and ELF digest for review. These are static bounds for the named routes. Measure device task watermarks separately.

## FBF-3 simple screens

To independently regenerate and verify the checked-in base totals, use the matched 5caf54ee9 ordinary X3 ELF (SHA-256
`fd35edb216f6c273ff389b08f9da49eb13f72794c2e99f7e883424cafae734e4`),
an ordinary candidate ELF, and its linked XP_FBF_COMPARE diagnostic ELF.
Give each image a separate output directory. With the toolchain on PATH:

```sh
python3 test/stack_routes/audit.py --elf "$BASE_ELF" --out "$OUT/base"
python3 test/stack_routes/audit.py --elf "$RELEASE_ELF" --out "$OUT/release" \
  --unit-base-audit "$OUT/base" --screen-mode release
python3 test/stack_routes/audit.py --elf "$COMPARE_ELF" --out "$OUT/compare" \
  --unit-base-audit "$OUT/base" --screen-mode compare
python3 test/stack_routes/test_screen_edges.py --audit "$OUT/compare" --base-audit "$OUT/base"
```

`simple-screen-stack.json` contains the linked frame sizes, indirect bindings,
tail-transfer CFI, selected task chains, unit-base totals and budget failures.
The diagnostic exercises capture, rejection, release and comparison. The
ordinary image checks bypass and the shared native text/SD observation paths.
The negative check removes one real instruction or target at a time from a copy
of the diagnostic disassembly and checks that the audit rejects each omission.
The unit gate applies the 800 B margin to growing paths. It lists unchanged or
smaller over-ceiling paths separately under `inherited_excess`. The older
integrated gate still runs independently.

For an ELF with the Settings section row guard, run
`python3 test/stack_routes/test_settings_rows.py --audit "$OUT/release"`
and repeat with `"$OUT/compare"`. The test removes routes and instructions
from an in-memory copy of each linked audit. In `simple-screen-stack.json`,
`settings-rows/rebuild/` covers descriptor reserve and growth, string-vector
assignment, and allocator failure. The string fill and copy bounds include
allocation even for a nonempty source string. The section currently assigns an
empty string. The `loop` and `render` row-guard routes include the deepest
returning scheduler continuation, the fatal assertion bound, and release.
The report retains the input prefixes, release instructions, call-site
evidence, fixed frames, and task margins for each ELF.
