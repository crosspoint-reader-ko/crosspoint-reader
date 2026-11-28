# UC8253 host peripheral regression

From the reader checkout, run with Python 3, the repository's Rust toolchain and a C++20 compiler on a POSIX host.

```sh
python3 test/transfer_host/run.py --reader HEAD --build /tmp/transfer-host-results
```

The runner resolves the reader commit and its SDK gitlink. Pass `--sdk <revision>` to require a specific SDK. Each build reads the source blobs from Git, hashes the materialized bytes against their blob IDs, and records the IDs in `source-blobs.json`. The build directory contains the host executable and a separate log with the process exit status for each case. Use a separate build directory for each pin.

## What runs

The test builds the production SDK translation units `RustPanelDriver.cpp`, `EpdBus.cpp` and `X3BandTransfer.cpp`. It also builds the production reader `xp-display` crate with the UC8253 feature. A host ABI bridge connects the public SDK calls to the Rust controller. Its bus port forwards UC8253 calls to the driver's real bus table and calls the SDK's real `freeink_x3_reverse_band` with that table's context. The shipping Rust FFI selects the reverse-band hook only for a bare-metal target. The host bridge supplies that connection explicitly.

The pixel source generates row- and column-dependent bytes. GPIO, SPI, IDF interrupt registration, heap capabilities and clocks are host peripherals. A normal completion calls the registered function directly on the host thread. The peripheral counts every FIFO launch and every SPI API write, including writes outside panel selection. A fatal child terminates through the host C library's `abort()`. The parent checks its signal and the boundary events.

Line numbers below identify SDK `50733e37` and reader `6bcaa368`.

| Case | Production statements reached | What the host gate observes |
| --- | --- | --- |
| Source abandonment | The second source paint calls `RustPanelDriver::abandonResidentText` (line 482). Its bus lookup enters `X3BandTransfer::abortSource` (line 134). | After one 64-byte launch with CS low and the transfer interrupt enabled, CS rises once, the peripheral interrupt is masked, the diagnostic runs and the child receives SIGABRT. The counters stay fixed. A different bus with no attached transfer returns normally. |
| Persistent USR and UPDATE, six cases | Rust `uc8253.rs` lines 205 and 429 drive the two BW planes. Line 484 drives gray through the SDK driver's gray-plane callback at line 463. The SDK executes `launch`, `drain`, `waitForBurst` and `waitUntilClear` in `X3BandTransfer.cpp` lines 32–98. | The first BW DTM2 has zero refreshes. The later BW DTM1 follows one refresh. The second gray LSB strip follows both 52,272-byte BW planes and the first 7,920-byte gray strip. The BW prefixes are 4,752 bytes for UPDATE and 4,816 for USR. The gray prefix is 64 bytes for both. Every captured FIFO byte is checked against the pixel pattern. From the marked status to termination, launch, SPI byte, command and refresh counts stay fixed. CS rises once after 1,001,000 simulated microseconds from first task poll. UPDATE takes 4,096 busy reads before handoff. |
| Status clears at final recheck | `waitUntilClear` line 84 checks the status again after reading the clock at the deadline. | Both USR and UPDATE can clear on this read. The child completes with the entire 120,384-byte payload in order. |
| Delayed completion | `drain` line 63 waits 200 ms, disables the interrupt, calls `waitForBurst` and `completed(this)` until drained, clears and re-enables. `finishGray` line 142 ends the transaction and sends its pending command. | With callback delivery withheld, the first manual drain starts at exactly 200 simulated ms. All 16 bands drain. On detach, CS is high, the source interrupt is off, and the last command is 0x92. |
| Submission rejected | `write` line 122 receives an interrupt-enable error for the second BW band or second gray strip and calls `writePolled` line 100. | A single refusal produces 80 row tails of 35 bytes, following the 64-byte prefix of each 99-byte row. Every output byte matches the same reference as the asynchronous path. |
| Resource refusal | `setResidentTextSource` line 1013 calls scalar nothrow new for the transfer owner. `prepare` line 14 allocates the 7,920-byte staging buffer and registers its handler. `release` line 23 frees retained resources. | An owner allocation refusal returns false before staging, registration or bus output. Attachment on the same bus then succeeds. A staging refusal skips registration. A registration refusal frees the allocated staging buffer. Both paths produce 1,216 complete polled rows. Each case checks allocation/free counts, duplicate attachment refusal, detach and clean reattachment. |
| Post-refresh cancellation request | `RustPanelDriver::abortPostRefresh` line 896 dispatches `OP_ABORT_POST`. UC8253 handles it at `uc8253.rs` line 738. | A public cancellation request between the last gray submission and detach leaves its open transaction and byte count intact. Detach drains the accepted band and issues 0x92. |

Twelve negative controls run fresh host children with the same production objects as the positive cases. Six ignore the requested CS rise at each deadline. One reselects the panel immediately after the USR deadline raises CS. Four source controls ignore the CS rise, ignore the interrupt mask, use the other valid bus, or re-enable the interrupt after the isolation diagnostic. Both directions of each transition are recorded through host abort. The last control observes the delayed gray transaction before detach. Each control must fail its designated assertion.

## Evidence boundaries

The host executes the SDK's active-bus lookup and isolation once invoked. The target-only call in `rust/crates/xp-ffi/src/app/epub/render_resources/bands.rs` lines 189–197, its raster-failure caller at line 210, `lib/hal/HalDisplay.cpp` line 151 and the SDK display facade at line 1194 are source-only in this suite. The synthetic second paint enters the public driver method directly. The production EPUB renderer, invalidated font generation, input scheduler, book owner and persistent storage are outside this executable.

The FIFO observations measure host peripheral submissions. Interrupt entry, electrical shifter timing, target panic/reboot and the saved/reopened page require separate evidence. Earlier firmware fault captures supply historical observations for those target boundaries. This suite neither reads those captures nor counts them as a pass.
