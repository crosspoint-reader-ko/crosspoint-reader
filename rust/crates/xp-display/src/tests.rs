use super::*;
use constants::*;

#[derive(Default)]
struct QuietBus(u32, u32, u32, u32, Option<std::vec::Vec<Wire>>);
extern crate std;
#[derive(Debug, PartialEq)]
enum Wire {
    Command(u8),
    Begin,
    Row(u16),
    End,
}
impl QuietBus {
    fn record(&mut self, event: Wire) {
        if let Some(trace) = self.4.as_mut() {
            trace.push(event);
        }
    }
}
impl Bus for QuietBus {
    fn cmd(&mut self, command: u8) {
        self.0 += 1;
        self.record(Wire::Command(command));
        self.1 += u32::from(command == 0x12 || command == 0x20);
    }
    fn data8(&mut self, _: u8) {
        self.0 += 1;
    }
    fn data_span(&mut self, _: &[u8]) {
        self.0 += 1;
    }
    fn cmd_data(&mut self, _: u8, _: &[u8]) {
        self.0 += 1;
    }
    fn txn_begin(&mut self) {
        self.record(Wire::Begin);
        self.0 += 1;
    }
    fn txn_cmd(&mut self, _: u8) {
        self.0 += 1;
    }
    fn txn_data(&mut self, _: u8) {
        self.0 += 1;
    }
    fn txn_write(&mut self, data: &[u8]) {
        if self.4.is_some() {
            assert_eq!(data.len(), 99);
            let row = u16::from_le_bytes([data[0], data[1]]);
            assert!(data[2..].iter().all(|v| *v == (row ^ 0xa5) as u8));
            self.record(Wire::Row(row));
        }
        self.2 += 1;
        self.0 += 1;
    }
    fn plane(&mut self, _: u8, _: &[u8], _: u16, _: RowOrder) -> Result<(), u32> {
        self.3 += 1;
        self.0 += 1;
        Ok(())
    }
    fn txn_end(&mut self) {
        self.record(Wire::End);
        self.0 += 1;
    }
    fn reset(&mut self, _: u16) {
        self.0 += 1;
    }
    fn reset_level(&mut self, _: u8) {
        self.0 += 1;
    }
    fn busy_level(&mut self) -> u8 {
        0
    }
    fn busy_wait(&mut self, _: u32, _: u32) {
        self.0 += 1;
    }
    fn refresh_wait(&mut self, _: u32) {
        self.0 += 1;
    }
    fn delay_ms(&mut self, _: u32) {
        self.0 += 1;
    }
    fn delay_us(&mut self, _: u32) {
        self.0 += 1;
    }
    fn clock_ms(&mut self) -> u32 {
        0
    }
    fn probe(&mut self, _: u32, _: u32) -> u32 {
        0
    }
}

#[test]
fn short_frames_are_rejected_before_io() {
    let mut panel = unsafe { Uc8253::new(16, 2, core::ptr::null()).unwrap() };
    let mut bus = QuietBus::default();
    for operation in [
        OP_DISPLAY,
        OP_DISPLAY_START,
        OP_DISPLAY_WINDOW,
        OP_GRAY_BASE,
        OP_GRAY_LSB,
    ] {
        assert_eq!(
            panel.execute(
                &mut bus,
                Request {
                    operation,
                    data: Some(&[0; 3]),
                    ..Request::default()
                }
            ),
            Err(INVALID)
        );
    }
    assert_eq!(bus.0, 0);
}

#[test]
fn short_strip_is_rejected_before_window_selection() {
    let mut panel = unsafe { Uc8253::new(16, 2, core::ptr::null()).unwrap() };
    let mut bus = QuietBus::default();
    assert_eq!(
        panel.execute(
            &mut bus,
            Request {
                operation: OP_GRAY_STRIP,
                height: 2,
                data: Some(&[0; 3]),
                ..Request::default()
            }
        ),
        Err(INVALID)
    );
    assert_eq!(bus.0, 0);
}

#[test]
fn invalid_geometry_and_lut_pointers_are_rejected() {
    assert!(unsafe { Uc8253::new(15, 2, core::ptr::null()) }.is_err());
    assert!(unsafe { Uc8253::new(16, 0, core::ptr::null()) }.is_err());
    let mut config = default_config();
    config.banks[0][0] = core::ptr::null();
    assert!(unsafe { Uc8253::new(16, 2, &config) }.is_err());
}

#[test]
fn invalid_modes_do_not_start_a_waveform() {
    let mut panel = unsafe { Uc8253::new(16, 2, core::ptr::null()).unwrap() };
    let mut bus = QuietBus::default();
    for operation in [OP_DISPLAY, OP_GRAY_BEGIN, OP_GRAY_STRIP] {
        assert_eq!(
            panel.execute(
                &mut bus,
                Request {
                    operation,
                    mode: 99,
                    data: Some(&[0; 4]),
                    ..Request::default()
                }
            ),
            Err(INVALID)
        );
    }
    assert_eq!(bus.0, 0);
}

struct FailingSource {
    calls: usize,
    fail: usize,
    short: bool,
}
impl frame::Source for FailingSource {
    fn rows(&self) -> u16 {
        1
    }
    fn paint(&mut self, _: u16, _: u16) -> Result<&[u8], u32> {
        self.calls += 1;
        if self.calls == self.fail {
            return Err(INVALID);
        }
        Ok(if self.short { &[0x12] } else { &[0x12, 0x34] })
    }
}
#[test]
fn failed_source_never_activates_partial_x3_ram() {
    for (fail, short) in [(1, false), (3, false), (8, false), (99, true)] {
        let mut panel = unsafe { Uc8253::new(16, 8, core::ptr::null()).unwrap() };
        let mut bus = QuietBus::default();
        let mut source = FailingSource {
            calls: 0,
            fail,
            short,
        };
        let result = panel.execute_source(
            &mut bus,
            Request {
                operation: OP_DISPLAY,
                data: Some(&[0; 16]),
                ..Request::default()
            },
            Some(&mut source),
        );
        assert_eq!(result, Err(INVALID));
        assert_eq!(bus.1, 0);
    }
}
#[cfg(feature = "ssd1677")]
#[test]
fn failed_source_never_activates_partial_x4_ram() {
    for (fail, short) in [(1, false), (3, false), (8, false), (99, true)] {
        let mut panel = ssd1677::Ssd1677::new(16, 8, 0, 0).unwrap();
        let mut bus = QuietBus::default();
        let mut source = FailingSource {
            calls: 0,
            fail,
            short,
        };
        let mut frame = frame::Frame::streamed(&mut source).unwrap();
        let result = panel.display_frame(
            &mut bus,
            &mut frame,
            None,
            ssd1677::Refresh::Full,
            false,
            false,
        );
        assert_eq!(result, Err(INVALID));
        assert_eq!(bus.1, 0);
    }
}

#[test]
fn x3_gray_upload_does_not_cross_the_bus_once_per_row() {
    let mut panel = unsafe { Uc8253::new(792, 528, core::ptr::null()).unwrap() };
    let mut bus = QuietBus::default();
    let data = [0xa5; 99 * 528];
    assert!(panel
        .execute(
            &mut bus,
            Request {
                operation: OP_GRAY_LSB,
                data: Some(&data),
                ..Request::default()
            }
        )
        .is_ok());
    assert_eq!(bus.2, 0, "whole-plane upload must bypass per-row bus calls");
    assert_eq!(bus.3, 1);
}

#[test]
fn resident_cleanup_preserves_both_complete_data_frames_and_closes_partial_writes() {
    struct Rows {
        band: [u8; 7920],
        fail_at: Option<u16>,
    }
    impl frame::Source for Rows {
        fn rows(&self) -> u16 {
            80
        }
        fn paint(&mut self, y: u16, rows: u16) -> Result<&[u8], u32> {
            if Some(y) == self.fail_at {
                return Err(INVALID);
            }
            let out = &mut self.band[..usize::from(rows) * 99];
            for (i, row) in out.chunks_exact_mut(99).enumerate() {
                let n = y + i as u16;
                row.fill((n ^ 0xa5) as u8);
                row[..2].copy_from_slice(&n.to_le_bytes());
            }
            Ok(out)
        }
    }
    for fail_at in [None, Some(480), Some(400)] {
        let mut panel = unsafe { Uc8253::new(792, 528, core::ptr::null()).unwrap() };
        let mut bus = QuietBus::default();
        bus.4 = Some(std::vec::Vec::new());
        let mut rows = Rows {
            band: [0; 7920],
            fail_at,
        };
        let result = panel.execute_source(
            &mut bus,
            Request {
                operation: OP_GRAY_CLEANUP,
                flags: FLAG_RESIDENT_SOURCE,
                ..Request::default()
            },
            Some(&mut rows),
        );
        let mut expected = std::vec::Vec::new();
        match fail_at {
            None => {
                assert!(result.is_ok());
                for cmd in [0x13, 0x10] {
                    expected.extend([Wire::Command(cmd), Wire::Begin]);
                    expected.extend((0..528).rev().map(Wire::Row));
                    expected.extend([Wire::End, Wire::Command(0x11)]);
                }
            }
            Some(480) => assert_eq!(result, Err(INVALID)),
            Some(_) => {
                assert_eq!(result, Err(INVALID));
                expected.extend([Wire::Command(0x13), Wire::Begin]);
                expected.extend((480..528).rev().map(Wire::Row));
                expected.push(Wire::End);
            }
        }
        assert_eq!(bus.4.unwrap(), expected);
    }
}
