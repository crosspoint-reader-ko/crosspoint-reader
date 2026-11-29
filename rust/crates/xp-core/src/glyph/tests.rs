use super::*;
use crate::font::raw::{FontData, Glyph, Group};
use core::{
    cell::UnsafeCell,
    ptr,
    sync::atomic::{AtomicU32, Ordering},
};

fn target(buffer: &mut [u8]) -> GlyphTarget {
    GlyphTarget {
        buffer: buffer.as_mut_ptr(),
        buffer_len: buffer.len() as u32,
        width: 32,
        height: 24,
        stride: 4,
        origin_y: 0,
        rows: 24,
        clip: Clip {
            left: 0,
            top: 0,
            right: 32,
            bottom: 24,
        },
        orientation: 3,
        plane: 0,
        absolute: 0,
        strip: 0,
        scanning: 0,
    }
}

#[test]
fn single_pixel_matches_rectangle_with_clips_and_bands() {
    for orientation in 0..4 {
        for (origin_y, rows) in [(0, 24), (0, 0), (5, 1), (7, 9), (24, 0)] {
            for clip in [
                Clip {
                    left: -9,
                    top: -7,
                    right: 40,
                    bottom: 40,
                },
                Clip {
                    left: 3,
                    top: 5,
                    right: 19,
                    bottom: 22,
                },
                Clip {
                    left: 8,
                    top: 6,
                    right: 8,
                    bottom: 10,
                },
            ] {
                for state in [false, true] {
                    let mut expected = [0x96; 160];
                    let mut actual = expected;
                    let mut t = target(&mut actual);
                    t.width = 29;
                    t.stride = 6;
                    t.origin_y = origin_y;
                    t.rows = rows;
                    t.buffer_len = (rows * t.stride) as u32;
                    t.orientation = orientation;
                    t.clip = clip;
                    let mut pixels = Surface::new(&t, &mut actual).unwrap();
                    let mut rectangles = Surface::new(&t, &mut expected).unwrap();
                    for y in -10..42 {
                        for x in -10..42 {
                            // Preserve gaps so touching padding or clipped pixels is visible.
                            if (x + y) % 3 == 0 {
                                pixels.pixel(x, y, state);
                                rectangles.fill(x, y, 1, 1, state);
                            }
                        }
                    }
                    pixels.pixel(i32::MIN, i32::MAX, state);
                    pixels.pixel(i32::MAX, i32::MIN, state);
                    assert_eq!(
                        actual, expected,
                        "orientation={orientation} band={origin_y}/{rows}"
                    );
                }
            }
        }
    }
}
fn draw() -> Draw {
    Draw {
        glyph: Glyph {
            width: 7,
            height: 9,
            advance_x: 16,
            left: 0,
            top: 0,
            data_length: 16,
            data_offset: 0,
        },
        x: 2,
        y: 2,
        ascender: 9,
        scale_num: 1,
        scale_den: 2,
        scale256: 384,
        kind: 0,
        two_bit: 1,
        state: 1,
        solid: 0,
    }
}
#[test]
fn truncations_and_invalid_descriptors_do_not_write() {
    let bitmap = [0xe7; 16];
    for kind in 0..4 {
        for len in 0..bitmap.len() {
            let mut buffer = [0x55; 96];
            let t = target(&mut buffer);
            let mut d = draw();
            d.kind = kind;
            assert!(!Surface::new(&t, &mut buffer)
                .unwrap()
                .draw(&bitmap[..len], &d));
            assert_eq!(buffer, [0x55; 96]);
        }
        for value in [i32::MIN, -1, 0, 4097, i32::MAX] {
            let mut buffer = [0x55; 96];
            let t = target(&mut buffer);
            let mut d = draw();
            d.kind = kind;
            if kind == 2 {
                d.scale_den = value;
            } else if kind == 3 {
                d.scale256 = value;
            } else {
                d.kind = 255;
            }
            assert!(!Surface::new(&t, &mut buffer).unwrap().draw(&bitmap, &d));
            assert_eq!(buffer, [0x55; 96]);
        }
    }
    let mut buffer = [0x55; 96];
    let mut oversized = target(&mut buffer);
    oversized.width = 65535;
    oversized.height = 65535;
    oversized.rows = 65535;
    oversized.stride = 8192;
    oversized.buffer_len = 8192 * 65535;
    assert!(!oversized.valid());
    for orientation in 4..=255 {
        let mut t = target(&mut buffer);
        t.orientation = orientation;
        assert!(!t.valid());
    }
    for plane in 3..=255 {
        let mut t = target(&mut buffer);
        t.plane = plane;
        assert!(!t.valid());
    }
    for len in 0..96 {
        let mut t = target(&mut buffer);
        t.buffer_len = len;
        assert!(!t.valid());
    }
    for v in [i32::MIN, -1, 0, i32::MAX] {
        let mut t = target(&mut buffer);
        t.width = v;
        assert!(!t.valid());
    }
}
#[test]
fn source_misses_and_generation_reject_before_dereference() {
    let generation = AtomicU32::new(1);
    let bytes = [0xff; 16];
    let glyph = draw().glyph;
    // All-zero pointers/counts/options/bool are a valid empty FontData.
    let mut font: FontData = unsafe { core::mem::zeroed() };
    font.glyph = &glyph;
    font.bitmap = bytes.as_ptr();
    font.is2_bit = true;
    let font = UnsafeCell::new(font);
    let mut source = BitmapSource {
        generation: &generation,
        captured_generation: 1,
        font: font.get(),
        glyph_count: 1,
        bitmap_len: 16,
        slots: ptr::null(),
        slot_count: 0,
        overflow_first: ptr::null(),
        overflow_stride: 0,
        overflow_count: 0,
    };
    unsafe extern "C" fn vector_miss(_: *mut core::ffi::c_void, _: *const Glyph) -> *const u8 {
        panic!("The bitmap view must not invoke vector callbacks");
    }
    unsafe { (*font.get()).vector_bitmap_handler = Some(vector_miss) };
    assert!(unsafe { source.resolve(ptr::dangling()) }.is_none());
    unsafe { (*font.get()).vector_bitmap_handler = None };
    let resolved = unsafe { source.resolve(&glyph) }.unwrap();
    assert_eq!(resolved.data, bytes.as_ptr());
    assert_eq!(resolved.len, 16);
    for len in 0..16 {
        source.bitmap_len = len;
        assert!(unsafe { source.resolve(&glyph) }.is_none());
    }
    source.bitmap_len = 16;
    source.overflow_first = &glyph;
    source.overflow_stride = 32;
    source.overflow_count = 1;
    assert!(unsafe { source.resolve(&glyph) }.is_none());
    source.overflow_count = 0;
    let group = Group {
        compressed_offset: 0,
        compressed_size: 0,
        uncompressed_size: 16,
        glyph_count: 1,
        first_glyph_index: 0,
    };
    unsafe {
        (*font.get()).groups = &group;
        (*font.get()).group_count = 1;
    }
    assert!(unsafe { source.resolve(&glyph) }.is_none());
    let entries = UnsafeCell::new([PageEntry {
        glyph_index: 0,
        buffer_offset: 0,
        aligned_offset: 0,
    }]);
    let slots = UnsafeCell::new([
        PageSlot {
            buffer: bytes.as_ptr(),
            font: font.get(),
            entries: entries.get().cast(),
            count: 1,
        },
        PageSlot {
            buffer: bytes.as_ptr(),
            font: font.get(),
            entries: entries.get().cast(),
            count: 1,
        },
    ]);
    source.slots = slots.get().cast();
    source.slot_count = 2;
    assert_eq!(
        unsafe { source.resolve(&glyph) }.unwrap().data,
        bytes.as_ptr()
    );
    unsafe { (*entries.get())[0].buffer_offset = u32::MAX };
    assert!(unsafe { source.resolve(&glyph) }.is_none());
    unsafe {
        (*entries.get())[0].buffer_offset = 0;
        (*slots.get())[1].entries = entries.get().cast();
    }
    // The first nonempty matching slot wins, even if later slots have the glyph.
    let missing = [PageEntry {
        glyph_index: 1,
        buffer_offset: 0,
        aligned_offset: 0,
    }];
    unsafe { (*slots.get())[0].entries = missing.as_ptr() };
    assert!(unsafe { source.resolve(&glyph) }.is_none());
    unsafe { (*slots.get())[0].count = 0 };
    source.slots = slots.get().cast();
    assert!(unsafe { source.resolve(&glyph) }.is_some());
    generation.store(2, Ordering::Relaxed);
    source.font = ptr::dangling();
    source.slots = ptr::dangling();
    assert!(unsafe { source.resolve(ptr::dangling()) }.is_none());
}

#[test]
fn page_shade_skips_overlay_gray_planes() {
    for (plane, absolute, changed) in [(1, 0, false), (2, 0, false), (1, 1, true), (0, 0, true)] {
        let mut buffer = [0u8; 96];
        let mut t = target(&mut buffer);
        t.plane = plane;
        t.absolute = absolute;
        Surface::new(&t, &mut buffer).unwrap().shade(0, 0, 16, 16);
        assert_eq!(
            buffer.iter().any(|&b| b != 0),
            changed,
            "plane {plane} absolute {absolute}"
        );
    }
}

#[test]
fn page_shade_matches_pixels_at_byte_clip_and_strip_edges() {
    for orientation in 0..4 {
        for origin in [0, 3, 23] {
            for (x, y, w, h) in [
                (-2, -1, 12, 8),
                (3, 4, 17, 19),
                (7, 8, 1, 1),
                (30, 22, 5, 4),
            ] {
                let mut expected = [0x5a; 96];
                let mut actual = expected;
                let mut t = target(&mut actual);
                t.orientation = orientation;
                t.origin_y = origin;
                t.rows = 24 - origin;
                t.clip = Clip {
                    left: 2,
                    top: 3,
                    right: 29,
                    bottom: 30,
                };
                Surface::new(&t, &mut actual).unwrap().shade(x, y, w, h);
                let mut reference = Surface::new(&t, &mut expected).unwrap();
                for py in y..y + h {
                    for px in x..x + w {
                        reference.pixel(px, py, px % 2 == 0 && py % 2 == 0);
                    }
                }
                assert_eq!(
                    actual, expected,
                    "orientation={orientation}, origin={origin}, rect={x},{y},{w},{h}"
                );
            }
        }
    }
}
