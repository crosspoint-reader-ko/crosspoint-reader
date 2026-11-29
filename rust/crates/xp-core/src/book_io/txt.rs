//! TXT/Markdown cache writer; preserves the original chunk and failure ordering.
use core::ffi::c_void;

pub const BUFFER_SIZE: usize = 8192;
pub type Read = unsafe extern "C" fn(*mut c_void, *mut u8, usize) -> i32;
pub type Write = unsafe extern "C" fn(*mut c_void, *const u8, usize) -> usize;

/// Nominal source bytes per TXT/MD chapter. A whole-file chapter makes the first
/// open convert and lay out the entire file; one chapter bounds that work.
pub const CHUNK_SIZE: usize = 32 * 1024;

/// Spine items for a source of `size` bytes. The last chunk takes the tail, so
/// every chunk is at least `CHUNK_SIZE - BUFFER_SIZE` bytes and never empty.
pub fn chunk_count(size: usize) -> usize {
    (size / CHUNK_SIZE).clamp(1, u16::MAX as usize)
}

/// Nominal size of chunk `index` for cumulative book sizes and progress.
pub fn chunk_size(size: usize, index: usize, count: usize) -> usize {
    if index + 1 < count {
        CHUNK_SIZE
    } else {
        size.saturating_sub(CHUNK_SIZE.saturating_mul(count.saturating_sub(1)))
    }
}

/// Cut offset inside `window`, which starts at a nominal chunk boundary: just
/// after the first line feed, else the first UTF-8 character start.
pub fn cut(window: &[u8]) -> usize {
    if let Some(at) = window.iter().position(|&byte| byte == b'\n') {
        return at + 1;
    }
    window
        .iter()
        .position(|&byte| byte & 0xc0 != 0x80)
        .unwrap_or(0)
}

/// Source byte range of chunk `index` in a source of `size` bytes. `read(offset,
/// buffer)` fills `buffer` from `offset` and returns the byte count. `buffer`
/// (at most `BUFFER_SIZE` is used) bounds the cut search, keeping the ranges
/// contiguous, ordered and non-empty.
pub fn chunk_range(
    size: usize,
    index: usize,
    buffer: &mut [u8],
    mut read: impl FnMut(usize, &mut [u8]) -> Option<usize>,
) -> Option<(usize, usize)> {
    let count = chunk_count(size);
    if index >= count {
        return None;
    }
    let window = buffer.len().min(BUFFER_SIZE);
    let mut boundary = |chunk: usize| -> Option<usize> {
        if chunk == 0 {
            return Some(0);
        }
        if chunk >= count {
            return Some(size);
        }
        let at = chunk * CHUNK_SIZE;
        let length = read(at, &mut buffer[..window])?.min(window);
        Some(at + cut(&buffer[..length]))
    };
    Some((boundary(index)?, boundary(index + 1)?))
}

/// Chunk index named by a TXT spine href: `content.html` is 0, `content<n>.html` is n.
pub fn chunk_index(href: &[u8]) -> Option<usize> {
    let digits = href.strip_prefix(b"content")?.strip_suffix(b".html")?;
    if digits.is_empty() {
        return Some(0);
    }
    if digits.len() > 5 || !digits.iter().all(u8::is_ascii_digit) {
        return None;
    }
    Some(
        digits
            .iter()
            .fold(0, |n, &digit| n * 10 + usize::from(digit - b'0')),
    )
}

/// Inverse of [`chunk_index`].
pub fn chunk_href(index: usize, out: &mut [u8; 23]) -> &[u8] {
    out[..7].copy_from_slice(b"content");
    let mut len = 7;
    if index > 0 {
        let mut digits = [0u8; 11];
        let (mut n, mut i) = (index, digits.len());
        while n > 0 {
            i -= 1;
            digits[i] = b'0' + (n % 10) as u8;
            n /= 10;
        }
        out[len..len + digits.len() - i].copy_from_slice(&digits[i..]);
        len += digits.len() - i;
    }
    out[len..len + 5].copy_from_slice(b".html");
    &out[..len + 5]
}

pub fn escaped_size(text: &[u8]) -> usize {
    text.iter().fold(0usize, |size, byte| {
        size.wrapping_add(match byte {
            b'&' => 5,
            b'<' | b'>' => 4,
            _ => 1,
        })
    })
}

pub fn escape(byte: u8) -> Option<&'static [u8]> {
    match byte {
        b'&' => Some(b"&amp;"),
        b'<' => Some(b"&lt;"),
        b'>' => Some(b"&gt;"),
        _ => None,
    }
}

struct Writer<'a> {
    buffer: &'a mut [u8; BUFFER_SIZE],
    position: usize,
    ok: bool,
    context: *mut c_void,
    write: Write,
}
impl Writer<'_> {
    fn flush(&mut self) {
        if self.position != 0 {
            let written =
                unsafe { (self.write)(self.context, self.buffer.as_ptr(), self.position) };
            self.ok &= written == self.position;
            self.position = 0;
        }
    }
    fn byte(&mut self, byte: u8) {
        self.buffer[self.position] = byte;
        self.position += 1;
        if self.position == BUFFER_SIZE {
            self.flush();
        }
    }
    fn text(&mut self, text: &[u8]) {
        for &byte in text {
            self.byte(byte);
        }
    }
    fn escaped(&mut self, text: &[u8]) {
        for &byte in text {
            if let Some(entity) = escape(byte) {
                self.text(entity);
            } else {
                self.byte(byte);
            }
        }
    }
}

/// # Safety
/// Callbacks obey their buffer bounds, do not retain pointers or reenter this
/// operation, and context is valid for both callbacks for the entire call.
pub unsafe fn stream(
    title: &[u8],
    tag: &[u8],
    input: &mut [u8; BUFFER_SIZE],
    output: &mut [u8; BUFFER_SIZE],
    context: *mut c_void,
    read: Read,
    write: Write,
) -> i32 {
    let mut out = Writer {
        buffer: output,
        position: 0,
        ok: true,
        context,
        write,
    };
    out.text(b"<?xml version=\"1.0\" encoding=\"utf-8\"?>\n");
    out.text(tag);
    out.byte(b'\n');
    out.text(b"<!DOCTYPE html>\n<html>\n<head><title>");
    out.escaped(title);
    out.text(b"</title></head>\n<body>\n");
    let mut first = true;
    let mut line_start = true;
    let mut spaces = 0usize;
    loop {
        let count = read(context, input.as_mut_ptr(), input.len());
        if count < 0 || count as usize > input.len() {
            return -1;
        }
        if count == 0 {
            break;
        }
        let bytes = &input[..count as usize];
        let skip = if first && bytes.starts_with(&[0xef, 0xbb, 0xbf]) {
            3
        } else {
            0
        };
        first = false;
        for &byte in &bytes[skip..] {
            match byte {
                b'\r' => continue,
                b'\n' => {
                    spaces = 0;
                    out.text(b"<br />");
                    line_start = true;
                    continue;
                }
                b' ' => {
                    if line_start {
                        out.text(b"&#160;");
                    } else {
                        spaces = spaces.wrapping_add(1);
                    }
                    continue;
                }
                _ => {}
            }
            if spaces != 0 {
                for _ in 1..spaces {
                    out.text(b"&#160;");
                }
                out.byte(b' ');
                spaces = 0;
            }
            line_start = false;
            if let Some(entity) = escape(byte) {
                out.text(entity);
            } else if byte < 0x20 && byte != b'\t' {
                out.byte(b' ');
            } else {
                out.byte(byte);
            }
        }
    }
    out.text(b"\n</body>\n</html>\n");
    out.flush();
    if out.ok {
        0
    } else {
        -2
    }
}

#[repr(u32)]
#[derive(Clone, Copy)]
pub enum CacheAction {
    Exists = 0,
    Mkdir = 1,
    Invalidate = 2,
    Begin = 3,
    BeginOpf = 4,
    Spine = 5,
    EndOpf = 6,
    BeginToc = 7,
    Toc = 8,
    EndToc = 9,
    End = 10,
    Book = 11,
    Cleanup = 12,
    Reload = 13,
}
pub type CacheControl = unsafe extern "C" fn(*mut c_void, u32) -> bool;

/// # Safety
/// Control performs the requested existing cache operation and borrows context
/// for the call. It must not reenter this transaction.
pub unsafe fn build_cache(context: *mut c_void, control: CacheControl) -> u32 {
    use CacheAction::*;
    if control(context, Exists as u32) {
        control(context, Invalidate as u32);
    } else {
        control(context, Mkdir as u32);
    }
    for action in [
        Begin, BeginOpf, Spine, EndOpf, BeginToc, Toc, EndToc, End, Book, Cleanup, Reload,
    ] {
        let ok = control(context, action as u32);
        if !ok && !matches!(action, Spine | Toc | Cleanup) {
            return action as u32;
        }
    }
    u32::MAX
}

/// # Safety
/// Candidate borrows the static NUL-terminated basename (null means use the book
/// basename) and extension for the call. It returns true for the first existing path.
pub unsafe fn find_cover(
    context: *mut c_void,
    candidate: unsafe extern "C" fn(*mut c_void, *const u8, *const u8) -> bool,
) {
    const EXTENSIONS: [&[u8]; 8] = [
        b".bmp\0", b".jpg\0", b".jpeg\0", b".png\0", b".BMP\0", b".JPG\0", b".JPEG\0", b".PNG\0",
    ];
    for name in [
        None,
        Some(b"cover\0".as_slice()),
        Some(b"Cover\0".as_slice()),
        Some(b"COVER\0".as_slice()),
    ] {
        for extension in EXTENSIONS {
            if candidate(
                context,
                name.map_or(core::ptr::null(), |name| name.as_ptr()),
                extension.as_ptr(),
            ) {
                return;
            }
        }
    }
}

#[repr(u32)]
#[derive(Clone, Copy)]
pub enum ValidateAction {
    Exists = 0,
    OpenHtml = 1,
    CloseHtml = 2,
    OpenRaw = 3,
    CloseRaw = 4,
    Invalidate = 5,
}

#[repr(u32)]
#[derive(Clone, Copy)]
pub enum ConvertAction {
    Exists = 0,
    Open = 1,
    Jpeg = 2,
    Png = 3,
    JpegThumb = 4,
    PngThumb = 5,
    Close = 6,
    Remove = 7,
}

#[repr(u32)]
#[derive(Clone, Copy)]
pub enum ImageKind {
    Unsupported = 0,
    Bmp = 1,
    Jpeg = 2,
    Png = 3,
}

#[repr(u32)]
#[derive(Clone, Copy)]
pub enum FileDiagnostic {
    VersionMismatch = 0,
    SizeChanged = 1,
    InvalidCache = 2,
}

#[repr(C)]
pub struct FileServices {
    pub context: *mut c_void,
    pub control: Option<unsafe extern "C" fn(*mut c_void, u32, i32, i32) -> bool>,
    pub read: Option<Read>,
    pub write: Option<Write>,
    pub size: Option<unsafe extern "C" fn(*mut c_void) -> usize>,
    pub diagnostic: Option<unsafe extern "C" fn(*mut c_void, u32, usize)>,
}
impl FileServices {
    unsafe fn diagnose(&self, event: FileDiagnostic, size: usize) {
        if let Some(diagnostic) = self.diagnostic {
            diagnostic(self.context, event as u32, size);
        }
    }
}
/// # Safety
/// Services borrow their context and file buffers only for each call.
/// Control/read/size are required, including for an empty cached source.
/// Write is unused and a missing diagnostic callback is silent.
pub unsafe fn validate(io: &FileServices, cached: usize, tag: &[u8]) -> bool {
    use ValidateAction::*;
    let (Some(control), Some(read)) = (io.control, io.read) else {
        return false;
    };
    if io.size.is_none() {
        return false;
    }
    let mut valid = true;
    if control(io.context, Exists as u32, 0, 0) {
        if control(io.context, OpenHtml as u32, 0, 0) {
            let mut header = [0u8; 80];
            let count = read(io.context, header.as_mut_ptr(), 79);
            if count > 0 && count < 80 {
                let end = header.iter().position(|b| *b == 0).unwrap_or(80);
                if !tag.is_empty() && !header[..end].windows(tag.len()).any(|part| part == tag) {
                    io.diagnose(FileDiagnostic::VersionMismatch, 0);
                    valid = false;
                }
            } else {
                valid = false;
            }
        } else {
            valid = false;
        }
        control(io.context, CloseHtml as u32, 0, 0);
    }
    if valid {
        if control(io.context, OpenRaw as u32, 0, 0) {
            if let Some(size) = io.size {
                if size(io.context) != cached {
                    let size = size(io.context);
                    io.diagnose(FileDiagnostic::SizeChanged, size);
                    valid = false;
                }
            }
        } else {
            valid = false;
        }
        control(io.context, CloseRaw as u32, 0, 0);
    }
    if !valid {
        io.diagnose(FileDiagnostic::InvalidCache, 0);
        control(io.context, Invalidate as u32, 0, 0);
    }
    valid
}
/// # Safety
/// Services obey validate's borrowing contract. Control is required, as are
/// read/write for BMP. Size/diagnostic are unused. Kind uses ImageKind values.
pub unsafe fn convert(io: &FileServices, kind: u32, height: i32) -> bool {
    use ConvertAction::*;
    let Some(control) = io.control else {
        return false;
    };
    let bmp_io = match (kind == ImageKind::Bmp as u32, io.read, io.write) {
        (true, Some(read), Some(write)) => Some((read, write)),
        (true, _, _) => return false,
        _ => None,
    };
    if !control(io.context, Exists as u32, 0, 0)
        || kind == ImageKind::Unsupported as u32
        || !control(io.context, Open as u32, 0, 0)
    {
        return false;
    }
    let success = if let Some((read, write)) = bmp_io {
        let mut buffer = [0u8; 128];
        loop {
            let count = read(io.context, buffer.as_mut_ptr(), buffer.len());
            if count <= 0 {
                break count == 0;
            }
            if count as usize > buffer.len()
                || write(io.context, buffer.as_ptr(), count as usize) != count as usize
            {
                break false;
            }
        }
    } else {
        let action = match (kind, height > 0) {
            (k, false) if k == ImageKind::Jpeg as u32 => Some(Jpeg),
            (k, false) if k == ImageKind::Png as u32 => Some(Png),
            (k, true) if k == ImageKind::Jpeg as u32 => Some(JpegThumb),
            (k, true) if k == ImageKind::Png as u32 => Some(PngThumb),
            _ => None,
        };
        action.is_some_and(|action| {
            if height > 0 {
                control(
                    io.context,
                    action as u32,
                    (f64::from(height) * 0.6) as i32,
                    height,
                )
            } else {
                control(io.context, action as u32, 0, 0)
            }
        })
    };
    control(io.context, Close as u32, 0, 0);
    if !success {
        control(io.context, Remove as u32, 0, 0);
    }
    success
}

#[cfg(test)]
mod tests {
    #[test]
    fn chunk_href_round_trips() {
        let mut buf = [0; 23];
        assert_eq!(super::chunk_href(0, &mut buf), b"content.html");
        for n in [0usize, 1, 9, 10, 640, 99_999] {
            let mut buf = [0; 23];
            assert_eq!(super::chunk_index(super::chunk_href(n, &mut buf)), Some(n));
        }
    }

    use super::*;
    extern crate alloc;
    use alloc::vec::Vec;

    fn ranges(source: &[u8]) -> Vec<(usize, usize)> {
        let mut buffer = [0u8; BUFFER_SIZE];
        (0..chunk_count(source.len()))
            .map(|index| {
                chunk_range(source.len(), index, &mut buffer, |offset, window| {
                    let bytes = &source[offset.min(source.len())..];
                    let count = bytes.len().min(window.len());
                    window[..count].copy_from_slice(&bytes[..count]);
                    Some(count)
                })
                .unwrap()
            })
            .collect()
    }

    fn check(source: &[u8]) -> Vec<(usize, usize)> {
        let ranges = ranges(source);
        assert_eq!(ranges.first().unwrap().0, 0);
        assert_eq!(ranges.last().unwrap().1, source.len());
        for pair in ranges.windows(2) {
            assert_eq!(pair[0].1, pair[1].0);
        }
        for &(start, end) in &ranges {
            assert!(source.is_empty() || start < end);
            // Never inside a UTF-8 sequence.
            assert!(start == source.len() || source[start] & 0xc0 != 0x80);
        }
        let total: usize = (0..ranges.len())
            .map(|index| chunk_size(source.len(), index, ranges.len()))
            .sum();
        assert_eq!(total, source.len());
        ranges
    }

    #[test]
    fn empty_and_small_files_are_one_chunk() {
        assert_eq!(check(b""), [(0, 0)]);
        assert_eq!(check(b"one line\n"), [(0, 9)]);
        let small = [b'a'; CHUNK_SIZE * 2 - 1];
        assert_eq!(check(&small), [(0, small.len())]);
    }

    #[test]
    fn cuts_after_line_feed() {
        let mut source = Vec::new();
        while source.len() < CHUNK_SIZE * 3 {
            source.extend_from_slice("가나다라 마바사 아자차카\n".as_bytes());
        }
        let ranges = check(&source);
        assert_eq!(ranges.len(), 3);
        for &(start, _) in &ranges[1..] {
            assert_eq!(source[start - 1], b'\n');
            assert!(start >= CHUNK_SIZE && start - (start / CHUNK_SIZE) * CHUNK_SIZE < BUFFER_SIZE);
        }
    }

    #[test]
    fn keeps_crlf_together() {
        let mut source = Vec::new();
        while source.len() < CHUNK_SIZE * 2 {
            source.extend_from_slice(b"line of text\r\n");
        }
        for &(start, _) in &check(&source)[1..] {
            assert_eq!(&source[start - 2..start], b"\r\n");
        }
    }

    #[test]
    fn without_newlines_cuts_at_utf8_boundary() {
        // Three-byte Hangul so nominal boundaries land inside sequences.
        let source = "한".repeat(CHUNK_SIZE).into_bytes();
        let ranges = check(&source);
        assert_eq!(ranges.len(), 3);
        for &(start, _) in &ranges[1..] {
            assert_eq!(start % 3, 0);
        }
    }

    #[test]
    fn long_line_falls_back_to_utf8_boundary() {
        // A line feed beyond the search window is not used.
        let mut source = "é".repeat(CHUNK_SIZE / 2 + BUFFER_SIZE).into_bytes();
        source.push(b'\n');
        source.extend_from_slice(&[b'x'; CHUNK_SIZE]);
        let ranges = check(&source);
        assert_eq!(ranges[1].0, CHUNK_SIZE);
    }

    #[test]
    fn rejects_out_of_range_and_read_errors() {
        let source = [b'a'; CHUNK_SIZE * 2];
        let mut buffer = [0u8; 16];
        assert!(chunk_range(source.len(), 2, &mut buffer, |_, _| Some(0)).is_none());
        assert!(chunk_range(source.len(), 1, &mut buffer, |_, _| None).is_none());
        // A single chunk needs no reads.
        assert_eq!(
            chunk_range(CHUNK_SIZE, 0, &mut buffer, |_, _| None),
            Some((0, CHUNK_SIZE))
        );
    }

    #[test]
    fn chunk_index_parses_spine_hrefs() {
        assert_eq!(chunk_index(b"content.html"), Some(0));
        assert_eq!(chunk_index(b"content7.html"), Some(7));
        assert_eq!(chunk_index(b"content65535.html"), Some(65535));
        assert_eq!(chunk_index(b"content-1.html"), None);
        assert_eq!(chunk_index(b"other.html"), None);
        assert_eq!(chunk_index(b"content123456.html"), None);
    }
}
