# FBF-5 Settings archive checks

The reference firmware remains the authenticated `5abe77cf4` build. The
`4717cc1cc` integration update changes tests and hosted CI only. For a fresh
capture of every role, leave `FBF5_REUSE_BASE` unset. To reuse verified stock
observations, set it to the earlier `measurements/` directory. The capture
script checks each retained stock image against the current build exports
and preserves its original emulator path. Archive admission checks the raw
stock traces again alongside the newly captured candidate.

Use Python 3.11 or newer. Set REPO to the firmware checkout, TIP to the full clean candidate Git SHA, CLI to the emulator CLI and STAGE to a new measurement directory. The tools use the checkout's panel_reference wire, heap, successful-script and flash checks and its simple_screen_wire band-index check. The paths in the commands below can be absolute or relative.

## Build pins

For each clean image, retain firmware.bin, firmware.elf, bootloader.bin, partitions.bin and boot_app0.bin under STAGE/images/BOARD/ROLE. For S3, produce the build receipt and linked board/tree symbols with `python3 build_s3.py CLEAN_CHECKOUT BOARD NEW_OUTPUT`. The build also checks the SDK revision. Export its `panel-build.json` with the binaries. C3 uses its existing source-tagged build receipt. Record the image pin before starting its workload. Generate the reference pins from the build exports before capture, outside STAGE. Generate the stage pins separately from the files the emulator opens, using their actual recorded paths. If the build was relocated, pass the exact original emulator image path with --recorded-image. The original run records are read without accessing that path on the verification machine.

```sh
python3 pin_image.py "$REPO" c3 release "$TIP" "$BUILD" "$STAGE/pins/c3/release.json" --cli "$CLI"
```

The C3 roles are base, release and compare. X4 Pro and Picco use board names x4pro and picco and roles base and release. The base source for all three is 5abe77cf4588209f01376a3931a2913fc245e494. The C3 unit-base ELF and the two source-tagged S3 unit-base ELFs have frozen digests. The ESP application descriptor ties the SHA-256 of the ELF to the actual boot application. Each independent pin includes the five member hashes, build source, ELF directory, and per-machine composed flash hashes. C3 pins cover X3 and X4. The UC8279d workload runs the same C3 image on X3 with the controller override. The verifier checks both the emulator ELF and the heap observer ELF in each raw start record.

## Measurements

Stage the base first for each case. The generation command checks the source capture before copying the retained files and excludes disposable emulator cards. The clock base needs its symbolized requests.json or requests.json.gz. The two unsupported-panel base and release roles need their measured spans.txt. The timed cases need the QMP burst.json. The S3 cases need all referenced frame PNGs and frames.json. All roles need complete raw heap traces, heap completion receipts, run and console records, script and PNG checkpoints. All C3 roles also need complete wire traces.

```sh
python3 admit_run.py "$STAGE" general base "$RAW_BASE" --repo "$REPO" --candidate "$TIP"
python3 admit_run.py "$STAGE" general release "$RAW_RELEASE" --repo "$REPO" --candidate "$TIP"
```

| Cases | Roles |
| --- | --- |
| general, controls, clock, bluetooth, koreader, status-cache, home-fixture, sync-fixture | base, release, compare |
| all-six, footnotes, popup, automatic-idle, paced-burst, timed, uc8279d, x4 | base, release, compare |
| timed-repeat, x4pro-sections, x4pro-settled, picco-sections | base, release |

There are 56 required captures in 20 cases. The seven keys in paced-burst.txt match the guest-timed burst sequence. Each paced key is followed by wait-quiet:2. The automatic-idle case preserves the prior CLI workload with its 200 ms quiet interval. Timed and timed-repeat use the emulator's guest clock, zero automatic quiet interval and a single QMP batch of seven 150 ms presses with 150 ms gaps. The verifier checks the guest-clock receipt and raw captured stream. The original preliminary host-issued zero-quiet experiment is outside this fixed final measurement matrix.

Every release wire stream is compared directly with the corresponding base. The second release timed burst is also compared with the first independent base. Every paced diagnostic stream is compared directly with its base. The diagnostic guest-timed report includes both full stream sizes, equality, 1-based inclusive CS and refresh intervals, and the digests of differing refresh groups. It tests every possible single contiguous deletion in the base at both CS and refresh boundaries. An empty deletion list means a single omission cannot explain the difference. Independent wire comparisons always include the reset sequence with timestamps normalized by panel_reference.

The S3 check reads every named PNG and all 19 Settings frames. For X4 Pro sections and Picco sections it waits for the completed Home redraw before issuing the first touch. A guest observer marks entry to the Settings activity. The verifier compares every Settings frame, its activity, and every allocation, free and reallocation from that entry onward. It records startup activities, refreshes, heap events and request counts separately for each role. The X4 Pro settled workload compares the complete refresh count and ordered requests from boot. All S3 traces must identify a direct successful reallocation using the old pointer recovered from the guest invocation stack, including when the callback runs on another core.

Every release pair must match the full ordered allocation requests within its measurement window. Clock ends on the guest return from the last blocking display in the Wi-Fi selection checkpoint. The heap observer records every display return with the raw event count and running heap digest. The ELF supplies the return PC. The verifier checks all 20 markers, the final activity and the whole frozen wire. It compares every allocation, free and reallocation through the final return in order, including its kind and requested size. It records the full trace and counts subsequent events and requests for each role. Three further independent stock boots must reproduce the window exactly. Stage those complete raw captures under `clock-stock/{1,2,3}`. Every workload retains the complete raw trace. Clock alone uses a guest end checkpoint.

## Profiles

Build the role-specific executable and its workload with `python3 PROFILE_TOOLS/build.py --repo REPO --out NEW_OUTPUT --build-pins INDEPENDENT_NEW_DIRECTORY`. Before any workload measurements, the builder runs the linked executable with `--identity` and writes its board, Git revision, SDK, generator digest and executable digest into the independent directory. Collect those records with `python3 collect_profile_pins.py INDEPENDENT_NEW_DIRECTORY BUILD_PINS/profile-builds.json` and copy that manifest to STAGE/pins. Place the complete workload output under STAGE/profiles. Required boards are X3, X4, X4PRO, X4CLASSIC, STICKY, METALIO_EINK4, PAPERMONO, EEGO_A4 and PICCO. Each base/tip pair includes the compiled binaries in bin/, the TSV, paint.requests, pixels.gz, and BOARD-result.json. Each compressed stream contains 288 complete packed frames. The verifier decompresses each role, checks its full byte length and SHA-256 against the separately frozen base, and sums allocator operations from the retained raw records. It also checks 24 section preparations, the binary and input hashes, their compiled Git/SDK/input identities, and the X3 candidate-only negative with the same rows and altered packed pixels.

## Generation and independent recheck

Run the regression suite and export only after the complete stage is present. The package command verifies the copied export, recomposes the boot flash for every role and records verified.json before publishing the new directory. Both verifier entry points check the whole matrix. verify_committed.py also checks that the recomputed results agree with the generation receipt. Neither entry point consumes a result index to decide which workloads to verify.

```sh
python3 test_archive.py "$REPO"
python3 verify_archive.py "$STAGE" --repo "$REPO" --candidate "$TIP" --pins "$BUILD_PINS" --frozen-profiles "$FROZEN" --out "$RECEIPT"
python3 package.py "$STAGE" --dest "$EXPORT" --repo "$REPO" --candidate "$TIP" --pins "$BUILD_PINS" --frozen-profiles "$FROZEN" --cli "$CLI"
python3 "$EXPORT/tools/verify_committed.py" "$EXPORT" --repo "$REPO" --candidate "$TIP" --pins "$BUILD_PINS" --frozen-profiles "$FROZEN" --cli "$CLI"
```

The base-only profile freeze has SHA-256 714ebee8639540f802f757f42d230d10bd4e9c11fda76e8f5a9455df7aec917a. The verifier pins that digest and the generator input hash independently. Verification requires the separately retained build pins. Both entry points compare them with the packaged copies before accepting the archive. A separate distribution SHA256SUMS can cover other report and audit files.

The frozen workload reference can be regenerated from the prior FBF-5 evidence with the following command. It reads the original base run bytes and pins the ordered screenshot and wire digests. The explicit paced workload uses the same seven key transitions and expected wire as the fully settled prior automatic-idle base.

```sh
python3 freeze_workloads.py "$REPO" "$PRIOR" "$NEW_REFERENCE"
cmp frozen-workloads.json "$NEW_REFERENCE"
```

To regenerate all 56 workload captures, three stock Clock controls and the nine profile pairs from an empty output directory, set `FBF5_BUNDLE` to the delivered round directory, `FBF_EVIDENCE` to the round containing the harness, and `FBF5_OUT` to an unused path. Run `bash test/settings_section_wire/reproduce.sh` from the pinned firmware checkout. The firmware images are inputs. The command rebuilds the profile binaries, records their identities before the draws, rechecks the firmware against the original build pins, and runs both package generation and verification.

The X4 Pro settled workload paces its first touch to completion of the second Home display. It retains the existing wait-quiet step and compares the complete run from boot. The observer in `settled_panels.c` copies each 48,000-byte monochrome plane and its two driver arguments. The verifier checks every completed display, including repeated frames. The X4 Pro and Picco sections workloads use the same first-touch checkpoint and compare from Settings entry.

On X3, the all-six diagnostic records the linked band entry and pixel comparison calls on both native-section refreshes in each group. The verifier checks all 384 bands against the allocation trace. The reproduction also runs the six real row owners through the shared prepared-text guard, which checks C, C++, and Rust allocations and text measurements on every replay.
