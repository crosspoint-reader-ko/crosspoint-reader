// Test ABI bridge. The controller and frame iteration are the reader's xp-display crate.
use core::{ffi::c_void, ptr, slice};
use xp_display::constants::INVALID;
use xp_display::frame::Source;
use xp_display::{Bus, Request, RowOrder, Uc8253};

extern "C" {
    fn host_bus(
        table: *const c_void,
        kind: u32,
        a: u32,
        b: u32,
        data: *const u8,
        len: usize,
    ) -> u32;
    fn host_paint(source: *mut c_void, y: u16, rows: u16) -> *const u8;
}
struct Port(*const c_void);
impl Port {
    fn send(&self, op: u32, a: u32, b: u32, data: &[u8]) -> u32 {
        unsafe { host_bus(self.0, op, a, b, data.as_ptr(), data.len()) }
    }
}
impl Bus for Port {
    fn cmd(&mut self, c: u8) {
        self.send(0, c.into(), 0, &[]);
    }
    fn data8(&mut self, d: u8) {
        self.send(1, d.into(), 0, &[]);
    }
    fn data_span(&mut self, d: &[u8]) {
        self.send(2, 0, 0, d);
    }
    fn cmd_data(&mut self, c: u8, d: &[u8]) {
        self.send(3, c.into(), 0, d);
    }
    fn txn_begin(&mut self) {
        self.send(4, 0, 0, &[]);
    }
    fn txn_cmd(&mut self, c: u8) {
        self.send(5, c.into(), 0, &[]);
    }
    fn txn_data(&mut self, c: u8) {
        self.send(6, c.into(), 0, &[]);
    }
    fn txn_write(&mut self, d: &[u8]) {
        self.send(7, 0, 0, d);
    }
    fn txn_end(&mut self) {
        self.send(8, 0, 0, &[]);
    }
    fn reverse_band(&mut self, d: &[u8]) -> Result<(), u32> {
        match self.send(9, 0, 0, d) {
            0 => Ok(()),
            e => Err(e),
        }
    }
    fn plane(&mut self, c: u8, d: &[u8], stride: u16, order: RowOrder) -> Result<(), u32> {
        match self.send(
            10,
            c.into(),
            u32::from(stride) | (u32::from(order as u8) << 16),
            d,
        ) {
            0 => Ok(()),
            e => Err(e),
        }
    }
    fn reset(&mut self, n: u16) {
        self.send(11, n.into(), 0, &[]);
    }
    fn reset_level(&mut self, v: u8) {
        self.send(12, v.into(), 0, &[]);
    }
    fn busy_level(&mut self) -> u8 {
        self.send(13, 0, 0, &[]) as u8
    }
    fn busy_wait(&mut self, p: u32, t: u32) {
        self.send(14, p, t, &[]);
    }
    fn refresh_wait(&mut self, t: u32) {
        self.send(15, t, 0, &[]);
    }
    fn delay_ms(&mut self, n: u32) {
        self.send(16, n, 0, &[]);
    }
    fn delay_us(&mut self, n: u32) {
        self.send(17, n, 0, &[]);
    }
    fn clock_ms(&mut self) -> u32 {
        self.send(18, 0, 0, &[])
    }
    fn probe(&mut self, k: u32, a: u32) -> u32 {
        self.send(19, k, a, &[])
    }
}
struct Pixels(*mut c_void);
impl Source for Pixels {
    fn rows(&self) -> u16 {
        80
    }
    fn paint(&mut self, y: u16, n: u16) -> Result<&[u8], u32> {
        let d = unsafe { host_paint(self.0, y, n) };
        if d.is_null() {
            return Err(INVALID);
        }
        Ok(unsafe { slice::from_raw_parts(d, usize::from(n) * 99) })
    }
}
#[no_mangle]
unsafe extern "C" fn host_init(state: *mut Uc8253, bytes: usize, w: u16, h: u16) -> u32 {
    assert!(bytes >= size_of::<Uc8253>() && state.is_aligned());
    state.write(Uc8253::new(w, h, ptr::null()).unwrap());
    0
}
#[no_mangle]
unsafe extern "C" fn host_run(
    state: &mut Uc8253,
    table: *const c_void,
    op: u32,
    mode: u32,
    flags: u32,
    arg: u32,
    y: u16,
    h: u16,
    data: *const u8,
    len: usize,
    source: *mut c_void,
    out: *mut u32,
) -> u32 {
    let r = Request {
        operation: op,
        mode,
        flags,
        arg,
        y,
        height: h,
        data: if data.is_null() {
            None
        } else {
            Some(slice::from_raw_parts(data, len))
        },
        ..Default::default()
    };
    let mut source_port = Pixels(source);
    match state.execute_source(
        &mut Port(table),
        r,
        (!source.is_null()).then_some(&mut source_port as &mut dyn Source),
    ) {
        Ok(result) => {
            if !out.is_null() {
                *out = result
            }
            0
        }
        Err(status) => status,
    }
}
