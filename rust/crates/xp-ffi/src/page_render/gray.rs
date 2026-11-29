//! X3 placements. An admitted text turn retains resolved bitmap spans under its font pin.
use super::*;
use crate::{
    app::{abi, resources::Buffer},
    font_registry::{self, Owner},
};
use core::{cell::Cell, ffi::c_void, sync::atomic::Ordering};
use xp_core::{
    font::Font,
    glyph::{Clip, Draw},
};

#[derive(Clone, Copy)]
#[repr(C)]
struct Entry {
    cp: u32,
    x: i16,
    y: i16,
    next: u16,
    style: u8,
    font: u8,
}
const NONE: u16 = u16::MAX;
const CAPACITY: usize = 1024;
const _: () = assert!(core::mem::size_of::<Entry>() == 12);

#[derive(Clone, Copy)]
#[repr(C)]
struct FrozenGlyph {
    bits: *const u8,
    left: i16,
    top: i16,
    width: u8,
    height: u8,
    link: u16,
}
const TWO_BIT: u16 = 1 << 15;
const LAST: u16 = TWO_BIT - 1;
#[cfg(target_pointer_width = "32")]
const _: () = assert!(core::mem::size_of::<FrozenGlyph>() == 12);

// The overflow pass packs positions from the front, shared bitmap descriptors from the back.
#[derive(Clone, Copy)]
#[repr(C)]
struct Position {
    left: i16,
    top: i16,
    glyph: u16,
}
#[derive(Clone, Copy, PartialEq, Eq)]
#[repr(C)]
struct Bitmap {
    bits: *const u8,
    width: u8,
    height: u8,
    two_bit: bool,
}
#[derive(Clone, Copy, PartialEq, Eq)]
enum Records {
    Buffered,
    Linked,
    Packed,
}

const FONT_SLOTS: usize = 8;
const RECORD_BYTES: usize = CAPACITY * core::mem::size_of::<Entry>();
const INDEX_OFFSET: usize = RECORD_BYTES + FONT_SLOTS * core::mem::size_of::<i32>();
pub(crate) const PLAN_BYTES: usize = INDEX_OFFSET + core::mem::size_of::<Index>();

pub(crate) struct GrayPlan {
    storage: Buffer,
}
// Keep the list index in the plan allocation. Buffered image renders never need it.
struct Index {
    heads: [u16; 7],
    tails: [u16; 7],
    descriptors: usize,
    count: usize,
    valid: Cell<bool>,
    records: Records,
    capacity_exceeded: bool,
    captured: u32,
    body_bottom: i32,
}
impl GrayPlan {
    pub(crate) fn new(resources: &'static abi::Resources) -> Option<Self> {
        let storage = Buffer::allocate(resources, abi::MEMORY_DEFAULT, PLAN_BYTES)?;
        unsafe {
            storage
                .as_ptr()
                .add(INDEX_OFFSET)
                .cast::<Index>()
                .write(Index {
                    heads: [NONE; 7],
                    tails: [NONE; 7],
                    descriptors: 0,
                    count: 0,
                    valid: Cell::new(false),
                    records: Records::Buffered,
                    capacity_exceeded: false,
                    captured: 0,
                    body_bottom: 0,
                });
        }
        Some(Self { storage })
    }
    fn index(&self) -> &Index {
        unsafe { &*self.storage.as_ptr().add(INDEX_OFFSET).cast::<Index>() }
    }
    fn index_mut(&mut self) -> &mut Index {
        unsafe { &mut *self.storage.as_ptr().add(INDEX_OFFSET).cast::<Index>() }
    }
    pub(super) fn invalidate(&self) {
        self.index().valid.set(false)
    }
    pub(crate) fn capacity_exceeded(&self) -> bool {
        self.index().capacity_exceeded
    }
    pub(crate) fn valid(&self) -> bool {
        self.index().valid.get()
    }
    pub(crate) fn freeze_bitmaps(&mut self) {
        self.index_mut().records = Records::Linked;
    }

    pub(crate) fn retry_packed(&mut self) -> bool {
        let index = self.index_mut();
        if !index.capacity_exceeded || index.records != Records::Linked {
            return false;
        }
        index.records = Records::Packed;
        index.count = 0;
        index.descriptors = 0;
        index.capacity_exceeded = false;
        index.body_bottom = 0;
        index.valid.set(false);
        true
    }
    pub(crate) unsafe fn current(&self, owner: *const Owner) -> bool {
        self.valid()
            && (*(*owner).registry.generation).load(Ordering::Acquire) == self.index().captured
    }
    pub(crate) fn body_bottom(&self) -> i32 {
        self.index().body_bottom
    }
    pub(super) unsafe fn add(
        &mut self,
        paint: &GlyphPaint,
        font: i32,
        style: u8,
        p: textm::draw::Placement,
    ) {
        if !self.index().valid.get() {
            return;
        }
        if p.glyph.is_null() || p.scale_num != p.scale_den {
            self.index().valid.set(false);
            return;
        }
        let glyph = *p.glyph;
        if glyph.width == 0 || glyph.height == 0 {
            return;
        }
        let Some(bits) = paint.source.resolve(p.glyph) else {
            self.index().valid.set(false);
            return;
        };
        let (Ok(x), Ok(y)) = (i16::try_from(paint.x + p.x), i16::try_from(paint.y + p.y)) else {
            self.index().valid.set(false);
            return;
        };
        let left = i32::from(x) + i32::from(glyph.left);
        let top = i32::from(y) - i32::from(glyph.top);
        self.index_mut().body_bottom = self.index().body_bottom.max(top + i32::from(glyph.height));
        let (start, end) = xp_core::strip::row_bounds(
            &paint.target,
            Clip {
                left,
                top,
                right: left + i32::from(glyph.width),
                bottom: top + i32::from(glyph.height),
            },
        );
        let entries = self.storage.as_ptr().cast::<Entry>();
        let start = start.clamp(0, 528);
        let end = end.clamp(0, 528);
        if start >= end {
            return;
        }
        if self.index().records != Records::Buffered {
            let (Ok(left), Ok(top)) = (left.try_into(), top.try_into()) else {
                self.invalidate();
                return;
            };
            let format = if (*paint.source.font).is2_bit {
                TWO_BIT
            } else {
                0
            };
            if self.index().records == Records::Packed {
                self.add_packed(
                    left,
                    top,
                    Bitmap {
                        bits: bits.data,
                        width: glyph.width,
                        height: glyph.height,
                        two_bit: format == TWO_BIT,
                    },
                );
                return;
            }
            let record = FrozenGlyph {
                bits: bits.data,
                left,
                top,
                width: glyph.width,
                height: glyph.height,
                link: format | LAST,
            };
            let records = self.storage.as_ptr().cast::<FrozenGlyph>();
            for strip in start / 80..(end + 79) / 80 {
                let n = self.index().count;
                if n >= RECORD_BYTES / core::mem::size_of::<FrozenGlyph>() {
                    self.index_mut().capacity_exceeded = true;
                    self.invalidate();
                    return;
                }
                let i = strip as usize;
                let prev = self.index().tails[i];
                records.add(n).write(record);
                if prev == NONE {
                    self.index_mut().heads[i] = n as u16;
                } else {
                    let link = &mut (*records.add(usize::from(prev))).link;
                    *link = (*link & TWO_BIT) | n as u16;
                }
                self.index_mut().tails[i] = n as u16;
                self.index_mut().count += 1;
            }
            return;
        }
        let fonts = self.storage.as_ptr().add(RECORD_BYTES).cast::<i32>();
        let font_index = match slice::from_raw_parts(fonts, self.index().descriptors)
            .iter()
            .position(|id| *id == font)
        {
            Some(i) => i,
            None if self.index().descriptors < FONT_SLOTS => {
                fonts.add(self.index().descriptors).write(font);
                self.index_mut().descriptors += 1;
                self.index().descriptors - 1
            }
            None => {
                self.index().valid.set(false);
                return;
            }
        };
        for strip in start / 80..(end + 79) / 80 {
            if self.index().count == CAPACITY {
                self.index_mut().capacity_exceeded = true;
                self.index().valid.set(false);
                return;
            }
            let i = strip as usize;
            let n = self.index().count as u16;
            entries.add(self.index().count).write(Entry {
                font: font_index as u8,
                cp: p.codepoint,
                x,
                y,
                next: NONE,
                style,
            });
            if self.index().tails[i] == NONE {
                self.index_mut().heads[i] = n
            } else {
                (*entries.add(self.index().tails[i] as usize)).next = n;
            }
            self.index_mut().tails[i] = n;
            self.index_mut().count += 1;
        }
    }
    unsafe fn bitmap(&self, id: usize) -> *mut Bitmap {
        self.storage
            .as_ptr()
            .add(RECORD_BYTES)
            .cast::<Bitmap>()
            .sub(id + 1)
    }

    #[inline(never)]
    unsafe fn add_packed(&mut self, left: i16, top: i16, bitmap: Bitmap) {
        let count = self.index().count;
        let descriptors = self.index().descriptors;
        let positions = self.storage.as_ptr().cast::<Position>();
        let last = count
            .checked_sub(1)
            .map(|i| usize::from((*positions.add(i)).glyph));
        let id = last
            .filter(|&i| *self.bitmap(i) == bitmap)
            .or_else(|| (0..descriptors).find(|&i| *self.bitmap(i) == bitmap))
            .unwrap_or(descriptors);
        let next = descriptors + usize::from(id == descriptors);
        if (count + 1) * core::mem::size_of::<Position>() + next * core::mem::size_of::<Bitmap>()
            > RECORD_BYTES
        {
            self.index_mut().capacity_exceeded = true;
            self.invalidate();
            return;
        }
        if id == descriptors {
            self.bitmap(id).write(bitmap);
            self.index_mut().descriptors = next;
        }
        positions.add(count).write(Position {
            left,
            top,
            glyph: id as u16,
        });
        self.index_mut().count += 1;
    }

    #[inline(never)]
    unsafe fn replay_packed(&self, t: &xp_core::glyph::GlyphTarget, surface: &mut Surface<'_>) {
        for p in slice::from_raw_parts(self.storage.as_ptr().cast::<Position>(), self.index().count)
        {
            let bitmap = *self.bitmap(usize::from(p.glyph));
            let left = i32::from(p.left);
            let top = i32::from(p.top);
            let (start, end) = xp_core::strip::row_bounds(
                t,
                Clip {
                    left,
                    top,
                    right: left + i32::from(bitmap.width),
                    bottom: top + i32::from(bitmap.height),
                },
            );
            if end > t.origin_y && start < t.origin_y + t.rows {
                let len = (usize::from(bitmap.width)
                    * usize::from(bitmap.height)
                    * if bitmap.two_bit { 2 } else { 1 })
                .div_ceil(8);
                surface.draw_bitmap_at(
                    slice::from_raw_parts(bitmap.bits, len),
                    p.left,
                    p.top,
                    bitmap.width,
                    bitmap.height,
                    bitmap.two_bit,
                );
            }
        }
    }

    #[inline(never)]
    pub(crate) unsafe fn replay(&mut self) -> bool {
        if !self.index().valid.get() {
            return false;
        }
        let Some(target) = snapshot() else {
            return false;
        };
        let t = &target.glyphs;
        if t.strip == 0
            || t.absolute != 0
            || t.plane > 2
            || t.origin_y % 80 != 0
            || !(0..528).contains(&t.origin_y)
            || t.rows != (528 - t.origin_y).min(80)
            || t.height != 528
        {
            return false;
        }
        if (*(*target.fonts).registry.generation).load(Ordering::Relaxed) != self.index().captured {
            self.index().valid.set(false);
            return false;
        }
        let bytes = slice::from_raw_parts_mut(t.buffer, t.buffer_len as usize);
        let mut surface = Surface::from_validated(t, bytes);
        if self.index().records == Records::Packed {
            self.replay_packed(t, &mut surface);
            return true;
        }
        if self.index().records == Records::Linked {
            let mut index = self.index().heads[(t.origin_y / 80) as usize];
            while index != NONE && index != LAST {
                let g = *self
                    .storage
                    .as_ptr()
                    .cast::<FrozenGlyph>()
                    .add(usize::from(index));
                let two = g.link & TWO_BIT != 0;
                let len = (usize::from(g.width) * usize::from(g.height) * if two { 2 } else { 1 })
                    .div_ceil(8);
                surface.draw_bitmap_at(
                    slice::from_raw_parts(g.bits, len),
                    g.left,
                    g.top,
                    g.width,
                    g.height,
                    two,
                );
                index = g.link & LAST;
            }
            return true;
        }
        let mut source: BitmapSource = core::mem::zeroed();
        let mut selected = None;
        let mut index = self.index().heads[(t.origin_y / 80) as usize];
        while index != NONE {
            let e = self
                .storage
                .as_ptr()
                .cast::<Entry>()
                .add(index as usize)
                .read();
            if selected != Some((e.font, e.style)) {
                let fonts = self.storage.as_ptr().add(RECORD_BYTES).cast::<i32>();
                let data = Owner::data(target.fonts, *fonts.add(usize::from(e.font)), e.style);
                if data.is_null() {
                    self.index().valid.set(false);
                    break;
                }
                font_registry::xp_font_registry_source(target.fonts, data, &mut source);
                selected = Some((e.font, e.style));
            }
            let data = &*source.font;
            let (_, g) = Font::new(data).glyph_with_pointer(e.cp);
            let Some(bits) = source.resolve(g) else {
                self.index().valid.set(false);
                break;
            };
            let d = Draw {
                glyph: *g,
                x: e.x.into(),
                y: e.y.into(),
                ascender: data.ascender,
                scale_num: 1,
                scale_den: 1,
                scale256: 256,
                kind: Kind::Normal as u8,
                two_bit: data.is2_bit.into(),
                state: 1,
                solid: 0,
            };
            surface.draw(slice::from_raw_parts(bits.data, bits.len as usize), &d);
            index = e.next;
        }
        if !self.index().valid.get() {
            bytes.fill(0);
        }
        self.index().valid.get()
    }
}

pub(crate) unsafe fn snapshot() -> Option<direct::Target> {
    let mut out = core::mem::MaybeUninit::uninit();
    if direct::xp_native_render_target(out.as_mut_ptr(), ptr::null_mut()) == 0 {
        return None;
    }
    let t = out.assume_init();
    (t.glyphs.valid() && !t.glyphs.buffer.is_null() && !t.fonts.is_null()).then_some(t)
}

// Speculative layout may read resident tables only. A dynamic lookup abandons
// the plan; the ordinary draw performs the lookup with its original lifetime.
struct Resident<'a> {
    provider: &'a Provider,
    missed: Cell<bool>,
}
unsafe extern "C" fn family(ctx: *mut c_void, id: i32, out: *mut textm::native::Family) {
    let r = &*ctx.cast::<Resident>();
    (r.provider.family)(r.provider.context, id, out)
}
unsafe fn miss(ctx: *mut c_void) {
    (*ctx.cast::<Resident>()).missed.set(true)
}
unsafe extern "C" fn glyph(ctx: *mut c_void, _: i32, _: u32, _: u8, _: *mut textm::Glyph) -> u8 {
    miss(ctx);
    0
}
unsafe extern "C" fn coverage(ctx: *mut c_void, _: i32, _: u32, _: u8) -> u8 {
    miss(ctx);
    0
}
unsafe extern "C" fn kern(ctx: *mut c_void, _: i32, _: u32, _: u32, _: u8) -> i8 {
    miss(ctx);
    0
}
unsafe extern "C" fn no_bidi_workspace() -> *mut xp_core::bidi::Workspace {
    ptr::null_mut()
}
unsafe extern "C" fn prewarm(ctx: *mut c_void, _: i32, _: *const u8, _: usize, _: u8) {
    miss(ctx)
}

#[inline(never)]
pub(crate) unsafe fn prepare(plan: &mut GrayPlan, arena: &[u8], font: i32, x: i32, y: i32) {
    let Some(target) = snapshot() else { return };
    let t = &target.glyphs;
    if target.inverted != 0 || t.strip != 0 || t.height != 528 || t.width != 792 || t.scanning != 0
    {
        return;
    }
    let normal = font_registry::xp_font_registry_provider(target.fonts.cast());
    let resident = Resident {
        provider: &normal,
        missed: Cell::new(false),
    };
    let provider = Provider {
        context: ptr::from_ref(&resident).cast_mut().cast(),
        family,
        glyph,
        coverage,
        kern,
        prewarm,
        bidi_acquire: no_bidi_workspace,
        diagnostic: None,
        ..normal
    };
    plan.index_mut().captured = (*normal.generation).load(Ordering::Relaxed);
    plan.index().valid.set(true);
    let status = direct::record_gray(arena, &target, &provider, plan, font, x, y);
    plan.index().valid.set(
        plan.index().valid.get()
            && status == 0
            && !resident.missed.get()
            && plan.index().captured == (*normal.generation).load(Ordering::Relaxed),
    );
}
