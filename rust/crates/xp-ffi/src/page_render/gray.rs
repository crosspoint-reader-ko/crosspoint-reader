//! Frame-local X3 text placements. Re-resolve each glyph against the live font registry.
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

const FONT_SLOTS: usize = 8;
const RECORD_BYTES: usize = CAPACITY * core::mem::size_of::<Entry>();
pub(crate) const PLAN_BYTES: usize = RECORD_BYTES + FONT_SLOTS * core::mem::size_of::<i32>();

pub(crate) struct GrayPlan {
    storage: Buffer,
    heads: [u16; 7],
    tails: [u16; 7],
    fonts: usize,
    count: usize,
    pub(crate) valid: Cell<bool>,
    captured: u32,
}
impl GrayPlan {
    pub(crate) fn new(resources: &'static abi::Resources) -> Option<Self> {
        Some(Self {
            storage: Buffer::allocate(resources, abi::MEMORY_DEFAULT, PLAN_BYTES)?,
            heads: [NONE; 7],
            tails: [NONE; 7],
            fonts: 0,
            count: 0,
            valid: Cell::new(false),
            captured: 0,
        })
    }
    pub(super) unsafe fn add(
        &mut self,
        paint: &GlyphPaint,
        font: i32,
        style: u8,
        p: textm::draw::Placement,
    ) {
        if !self.valid.get() {
            return;
        }
        if p.glyph.is_null() || p.scale_num != p.scale_den {
            self.valid.set(false);
            return;
        }
        let glyph = *p.glyph;
        if glyph.width == 0 || glyph.height == 0 {
            return;
        }
        if paint.source.resolve(p.glyph).is_none() {
            self.valid.set(false);
            return;
        }
        let (Ok(x), Ok(y)) = (i16::try_from(paint.x + p.x), i16::try_from(paint.y + p.y)) else {
            self.valid.set(false);
            return;
        };
        let left = i32::from(x) + i32::from(glyph.left);
        let top = i32::from(y) - i32::from(glyph.top);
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
        let fonts = self.storage.as_ptr().add(RECORD_BYTES).cast::<i32>();
        let font_index = match slice::from_raw_parts(fonts, self.fonts)
            .iter()
            .position(|id| *id == font)
        {
            Some(i) => i,
            None if self.fonts < FONT_SLOTS => {
                fonts.add(self.fonts).write(font);
                self.fonts += 1;
                self.fonts - 1
            }
            None => {
                self.valid.set(false);
                return;
            }
        };
        for strip in start / 80..(end + 79) / 80 {
            if self.count == CAPACITY {
                self.valid.set(false);
                return;
            }
            let i = strip as usize;
            let n = self.count as u16;
            entries.add(self.count).write(Entry {
                font: font_index as u8,
                cp: p.codepoint,
                x,
                y,
                next: NONE,
                style,
            });
            if self.tails[i] == NONE {
                self.heads[i] = n
            } else {
                (*entries.add(self.tails[i] as usize)).next = n;
            }
            self.tails[i] = n;
            self.count += 1;
        }
    }
    #[inline(never)]
    pub(crate) unsafe fn replay(&mut self) -> bool {
        if !self.valid.get() {
            return false;
        }
        let Some(target) = snapshot() else {
            return false;
        };
        let t = &target.glyphs;
        if t.strip == 0
            || t.absolute != 0
            || !(1..=2).contains(&t.plane)
            || t.origin_y % 80 != 0
            || !(0..528).contains(&t.origin_y)
            || t.rows != (528 - t.origin_y).min(80)
            || t.height != 528
        {
            return false;
        }
        if (*(*target.fonts).registry.generation).load(Ordering::Relaxed) != self.captured {
            self.valid.set(false);
            return false;
        }
        let bytes = slice::from_raw_parts_mut(t.buffer, t.buffer_len as usize);
        let mut surface = Surface::from_validated(t, bytes);
        let mut source: BitmapSource = core::mem::zeroed();
        let mut selected = None;
        let mut index = self.heads[(t.origin_y / 80) as usize];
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
                    self.valid.set(false);
                    break;
                }
                font_registry::xp_font_registry_source(target.fonts, data, &mut source);
                selected = Some((e.font, e.style));
            }
            let data = &*source.font;
            let (_, g) = Font::new(data).glyph_with_pointer(e.cp);
            let Some(bits) = source.resolve(g) else {
                self.valid.set(false);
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
        if !self.valid.get() {
            bytes.fill(0);
        }
        self.valid.get()
    }
}

unsafe fn snapshot() -> Option<direct::Target> {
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
    plan.captured = (*normal.generation).load(Ordering::Relaxed);
    plan.valid.set(true);
    let status = direct::record_gray(arena, &target, &provider, plan, font, x, y);
    plan.valid.set(
        plan.valid.get()
            && status == 0
            && !resident.missed.get()
            && plan.captured == (*normal.generation).load(Ordering::Relaxed),
    );
}
