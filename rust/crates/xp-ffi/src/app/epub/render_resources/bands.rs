//! One resident UC8253 presentation, borrowed by the SDK until synchronous detach.
use super::*;
use crate::{
    app::resources::Buffer as Allocation, display_source::DisplaySource, page_render::gray,
};
use core::{
    cell::{Cell, RefCell, UnsafeCell},
    ffi::c_void,
    mem::MaybeUninit,
    ptr, slice,
};

const WIDTH: usize = 792;
const HEIGHT: usize = 528;
const STRIDE: usize = WIDTH / 8;
const ROWS: usize = 80;
const BYTES: usize = ROWS * STRIDE;

struct Status {
    mask: Allocation,
    left: usize,
    stride: usize,
    first: usize,
    end: usize,
}
impl Status {
    fn capture<P: physical::Physical, C: Context>(
        turn: &TextTurn<'_, '_, P, C>,
        scratch: *mut u8,
        paint_status: &StatusPainter<'_>,
    ) -> Option<()> {
        let call = turn.call;
        let mut target = unsafe { gray::snapshot()? };
        let owner = target.fonts;
        if owner != unsafe { call.resources.font_owner.get() }.cast() {
            return None;
        }
        let t = &mut target.glyphs;
        let orientation = t.orientation;
        let (width, height) = if orientation & 1 == 0 {
            (HEIGHT, WIDTH)
        } else {
            (WIDTH, HEIGHT)
        };
        let top = usize::try_from(call.frame.owner.frame.page.get().status_top)
            .ok()?
            .min(height);
        let rows = height - top;
        let logical_stride = width / 8;
        let logical_bytes = rows * logical_stride;
        if logical_bytes > BYTES {
            return None;
        }
        let (left, right, first, end) = match orientation {
            0 => (top, WIDTH, 0, HEIGHT),
            1 => (0, WIDTH, 0, rows),
            2 => (0, rows, 0, HEIGHT),
            _ => (0, WIDTH, top, HEIGHT),
        };
        let left = left / 8;
        let stride = right.div_ceil(8) - left;
        let bytes = stride * (end - first);
        if bytes > BYTES {
            return None;
        }
        let mask = Allocation::allocate(call.resources, abi::MEMORY_DEFAULT, bytes.max(1))?;
        unsafe {
            mask.as_ptr().write_bytes(255, bytes);
            scratch.write_bytes(255, logical_bytes);
        }
        t.buffer = scratch;
        t.buffer_len = logical_bytes as u32;
        t.width = width as i32;
        t.height = height as i32;
        t.stride = logical_stride as i32;
        t.origin_y = top as i32;
        t.rows = rows as i32;
        t.orientation = 3;
        t.strip = 1;
        let status = Self {
            mask,
            left,
            stride,
            first,
            end,
        };
        if !paint_status(Some(&mut target)) {
            return None;
        }
        let stamp =
            unsafe { (*(*owner).registry.generation).load(core::sync::atomic::Ordering::Acquire) };
        let logical = unsafe { slice::from_raw_parts(scratch, logical_bytes) };
        status.pack(logical, orientation, logical_stride, top);
        turn.status.replace(Some(status));
        turn.attach(scratch, stamp).then_some(())
    }

    fn pack(&self, logical: &[u8], orientation: u8, logical_stride: usize, top: usize) {
        let native = unsafe {
            slice::from_raw_parts_mut(self.mask.as_ptr(), self.stride * (self.end - self.first))
        };
        for (index, &byte) in logical.iter().enumerate() {
            if byte == 255 {
                continue;
            }
            let y = top + index / logical_stride;
            for bit in 0..8 {
                if byte & (0x80 >> bit) != 0 {
                    continue;
                }
                let x = (index % logical_stride) * 8 + bit;
                let (px, py) = match orientation {
                    0 => (y, HEIGHT - 1 - x),
                    1 => (WIDTH - 1 - x, HEIGHT - 1 - y),
                    2 => (WIDTH - 1 - y, x),
                    _ => (x, y),
                };
                native[(py - self.first) * self.stride + px / 8 - self.left] &= !(0x80 >> (px & 7));
            }
        }
    }
    fn overlay(&self, band: &mut [u8], y: usize, rows: usize) {
        for row in self.first.max(y)..self.end.min(y + rows) {
            let offset = (row - y) * STRIDE + self.left;
            let mask = unsafe {
                slice::from_raw_parts(
                    self.mask.as_ptr().add((row - self.first) * self.stride),
                    self.stride,
                )
            };
            for (dst, src) in band[offset..offset + self.stride].iter_mut().zip(mask) {
                *dst &= src;
            }
        }
    }
}

struct TextTurn<'a, 'b, P, C> {
    call: &'a Call<'b, P, C>,
    source: UnsafeCell<MaybeUninit<DisplaySource>>,
    status: RefCell<Option<Status>>,
    installed: Cell<bool>,
    fonts: RefCell<Option<crate::font_runtime::PresentationFonts>>,
    mirrored: Cell<usize>,
    mirror: Cell<*mut u8>,
}

#[inline(never)]
pub(super) fn render<P: physical::Physical, C: Context>(call: &Call<'_, P, C>) -> bool {
    let turn = TextTurn {
        call,
        source: UnsafeCell::new(MaybeUninit::uninit()),
        status: RefCell::new(None),
        installed: Cell::new(false),
        fonts: RefCell::new(None),
        mirrored: Cell::new(0),
        mirror: Cell::new(ptr::null_mut()),
    };
    render::render_resident(&turn);
    !turn.installed.get() || call.replay.physical.source(ptr::null_mut())
}

#[cold]
fn source_lost() -> ! {
    #[cfg(target_os = "none")]
    unsafe {
        extern "C" {
            fn freeink_x3_abandon_band();
        }
        freeink_x3_abandon_band();
    }
    panic!("resident font presentation invalidated");
}

unsafe extern "C" fn paint<P: physical::Physical, C: Context>(
    ctx: *mut c_void,
    scratch: *mut u8,
    y: u16,
    rows: u16,
) -> u32 {
    let turn = &*ctx.cast::<TextTurn<'_, '_, P, C>>();
    let y0 = usize::from(y);
    let count = usize::from(rows);
    if turn.mirrored.get() != 0 && !turn.raster(scratch, y, rows) {
        source_lost();
    }
    if HEIGHT - y0 - count == turn.mirrored.get() {
        ptr::copy_nonoverlapping(scratch, turn.mirror.get().add(y0 * STRIDE), count * STRIDE);
        turn.mirrored.set(HEIGHT - y0);
    }
    0
}

impl<P: physical::Physical, C: Context> TextTurn<'_, '_, P, C> {
    unsafe fn raster(&self, scratch: *mut u8, y: u16, rows: u16) -> bool {
        let p = self.call.replay.physical;
        let mode = p.query(physical::Query::Mode);
        p.operation(&physical::Op::new(physical::Kind::Mode));
        let mut begin = physical::Op::new(physical::Kind::StripBegin);
        begin.y = y;
        begin.rows = rows;
        begin.buffer = scratch;
        p.operation(&begin);
        let length = usize::from(rows) * STRIDE;
        scratch.write_bytes(255, length);
        let ok = self
            .call
            .gray
            .borrow_mut()
            .as_mut()
            .is_some_and(|plan| plan.replay());
        let band = slice::from_raw_parts_mut(scratch, length);
        let y = usize::from(y);
        let rows = usize::from(rows);
        if ok {
            self.status
                .borrow()
                .as_ref()
                .unwrap()
                .overlay(band, y, rows);
        }
        p.operation(&physical::Op::new(physical::Kind::StripEnd));
        let mut restore = physical::Op::new(physical::Kind::Mode);
        restore.mode = mode as u8;
        p.operation(&restore);
        ok
    }
    fn attach(&self, scratch: *mut u8, stamp: u32) -> bool {
        let call = self.call;
        let owner =
            unsafe { call.resources.font_owner.get() }.cast::<crate::font_registry::Owner>();
        let Some(lease) = (unsafe { crate::font_runtime::FontReadLease::acquire(owner) }) else {
            return false;
        };
        if unsafe { (*(*owner).registry.generation).load(core::sync::atomic::Ordering::Acquire) }
            != stamp
        {
            return false;
        }
        call.prepare_gray(true);
        if !call
            .gray
            .borrow()
            .as_ref()
            .is_some_and(|plan| plan.body_bottom() <= call.frame.owner.frame.page.get().status_top)
        {
            return false;
        }
        // Keep the first pixel band ready before any command can reach the panel.
        if !unsafe { self.raster(scratch, 480, 48) } {
            return false;
        }
        let source = self.source.get().cast::<DisplaySource>();
        unsafe {
            source.write(DisplaySource {
                struct_size: core::mem::size_of::<DisplaySource>() as u32,
                ctx: ptr::from_ref(self).cast_mut().cast(),
                scratch,
                capacity: BYTES as u32,
                rows: ROWS as u16,
                width: WIDTH as u16,
                paint: Some(paint::<P, C>),
            });
        }
        if !call.replay.physical.source(source) {
            return false;
        }
        let pin = lease.into_presentation();
        if !call
            .gray
            .borrow()
            .as_ref()
            .is_some_and(|plan| unsafe { plan.current(owner) })
        {
            call.replay.physical.source(ptr::null_mut());
            return false;
        }
        self.fonts.replace(Some(pin));
        self.installed.set(true);
        true
    }
}

impl<P: physical::Physical, C: Context> Renderer for TextTurn<'_, '_, P, C> {
    fn query(&self, q: Query) -> u32 {
        self.call.query(q)
    }
    #[inline(never)]
    fn prepare_resident(&self) -> render::Prepared {
        let call = self.call;
        let (mirror, len) = call.replay.physical.framebuffer();
        if len != STRIDE * HEIGHT || mirror.is_null() {
            return render::Prepared::Ordinary;
        }
        self.mirror.set(mirror);
        // The borrowed title and device status must be resolved before speculative allocations.
        call.replay.context.with_status_painter(|paint_status| {
            if call
                .frame
                .allocate(call.resources, PlaneBuffer::Scratch, BYTES)
                && Status::capture(self, call.frame.buffer(PlaneBuffer::Scratch), paint_status)
                    .is_some()
            {
                return;
            }
            self.status.take();
            call.gray.take();
            call.frame.owner.frame.scratch.release();
            call.execute(Command::Highlights);
            call.execute(Command::Page);
            paint_status(None);
        });
        if self.installed.get() {
            render::Prepared::Resident
        } else {
            render::Prepared::Buffered
        }
    }
    fn execute(&self, cmd: Command) -> u32 {
        if matches!(cmd, Command::Status)
            && self.call.frame.owner.frame.prewarm.state.get() == super::super::Scan::Scanning
        {
            // Prewarm the status fonts without lending a byte of the visible page to its pixel primitives.
            if let Some(mut target) = unsafe { gray::snapshot() } {
                target.glyphs.buffer = core::ptr::NonNull::<u8>::dangling().as_ptr();
                target.glyphs.buffer_len = 0;
                target.glyphs.rows = 0;
                self.call.replay.context.with_status_painter(|paint| {
                    paint(Some(&mut target));
                });
                return 0;
            }
        }
        if self.installed.get() {
            match cmd {
                Command::Status => return 0,
                Command::BorrowScratch => {
                    return u32::from(!self.call.frame.buffer(PlaneBuffer::Scratch).is_null())
                }
                Command::GrayBase(mode) => {
                    let mut op = physical::Op::new(physical::Kind::GrayBase);
                    op.mode = mode as u8;
                    return self.call.replay.physical.operation(&op);
                }
                Command::Page => {
                    if !self
                        .call
                        .gray
                        .borrow_mut()
                        .as_mut()
                        .is_some_and(|plan| unsafe { plan.replay() })
                    {
                        source_lost();
                    }
                    return 0;
                }
                _ => {}
            }
        }
        self.call.execute(cmd)
    }
}
