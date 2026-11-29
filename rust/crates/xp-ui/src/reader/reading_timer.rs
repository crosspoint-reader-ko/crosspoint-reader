//! Per-book reading time: monotonic accumulation with idle pause, and the
//! 16-byte `reading_stats.bin` record shared with the Korean C++ firmware.

pub const IDLE_TIMEOUT_MS: u32 = 5 * 60 * 1000;
pub const MIDSAVE_INTERVAL_MS: u32 = 5 * 60 * 1000;
/// Larger gaps come from child screens, sleep or stalls and are not reading.
pub const MAX_DELTA_MS: u32 = 2000;
pub const MIN_SESSION_SAVE_SEC: u32 = 30;

pub const FILE_NAME: &[u8] = b"/reading_stats.bin";
pub const FILE_SIZE: usize = 16;
const MAGIC: u32 = 0x454D_4954; // "TIME" little-endian
const VERSION: u8 = 1;

#[derive(Clone, Copy, Default, Debug, PartialEq, Eq)]
pub struct Stats {
    pub total_seconds: u32,
    pub session_count: u32,
}

impl Stats {
    /// Layout: magic u32, version u8, 3 reserved, total_seconds u32, session_count u32 (all LE).
    pub fn encode(&self) -> [u8; FILE_SIZE] {
        let mut out = [0; FILE_SIZE];
        out[..4].copy_from_slice(&MAGIC.to_le_bytes());
        out[4] = VERSION;
        out[8..12].copy_from_slice(&self.total_seconds.to_le_bytes());
        out[12..].copy_from_slice(&self.session_count.to_le_bytes());
        out
    }

    pub fn decode(bytes: &[u8]) -> Option<Self> {
        let bytes: &[u8; FILE_SIZE] = bytes.try_into().ok()?;
        let word = |at: usize| {
            u32::from_le_bytes([bytes[at], bytes[at + 1], bytes[at + 2], bytes[at + 3]])
        };
        if word(0) != MAGIC || bytes[4] != VERSION {
            return None;
        }
        Some(Self {
            total_seconds: word(8),
            session_count: word(12),
        })
    }
}

/// Clock values are wrapping milliseconds. Methods that return `true` ask the
/// caller to persist `stats()` now and report success with `saved()`.
#[derive(Clone, Copy, Default)]
pub struct ReadingTimer {
    stats: Stats,
    active: bool,
    dirty: bool,
    last_tick_ms: u32,
    last_input_ms: u32,
    last_save_ms: u32,
    pending_ms: u32,
    session_seconds: u32,
}

impl ReadingTimer {
    pub fn start(&mut self, stats: Stats, now: u32) {
        *self = Self {
            stats,
            active: true,
            last_tick_ms: now,
            last_input_ms: now,
            last_save_ms: now,
            ..Self::default()
        };
    }

    pub fn tick(&mut self, now: u32) -> bool {
        if !self.active {
            return false;
        }
        let mut delta = now.wrapping_sub(self.last_tick_ms);
        self.last_tick_ms = now;
        if delta > MAX_DELTA_MS {
            delta = 0;
        }
        if now.wrapping_sub(self.last_input_ms) >= IDLE_TIMEOUT_MS || delta == 0 {
            return false;
        }
        self.pending_ms += delta;
        if self.pending_ms >= 1000 {
            let seconds = self.pending_ms / 1000;
            self.pending_ms -= seconds * 1000;
            self.stats.total_seconds = self.stats.total_seconds.wrapping_add(seconds);
            self.session_seconds = self.session_seconds.wrapping_add(seconds);
            self.dirty = true;
        }
        if self.dirty
            && now.wrapping_sub(self.last_save_ms) >= MIDSAVE_INTERVAL_MS
            && self.session_seconds >= MIN_SESSION_SAVE_SEC
        {
            self.last_save_ms = now;
            return true;
        }
        false
    }

    pub fn notify_input(&mut self, now: u32) {
        if self.active {
            self.last_input_ms = now;
        }
    }

    /// Ends the session. A session of at least 30 s counts toward `session_count`.
    pub fn stop(&mut self, now: u32) -> bool {
        if !self.active {
            return false;
        }
        self.tick(now);
        if self.session_seconds >= MIN_SESSION_SAVE_SEC {
            self.stats.session_count = self.stats.session_count.wrapping_add(1);
            self.dirty = true;
        }
        self.active = false;
        self.dirty
    }

    /// Persist without ending the session (before sleep).
    pub fn flush(&self) -> bool {
        self.active && self.dirty
    }

    pub fn reset(&mut self, now: u32) -> bool {
        self.stats = Stats::default();
        self.session_seconds = 0;
        self.pending_ms = 0;
        self.dirty = false;
        if self.active {
            self.last_save_ms = now;
        }
        self.active
    }

    pub fn saved(&mut self) {
        self.dirty = false;
    }

    pub fn stats(&self) -> Stats {
        self.stats
    }
}

/// "45m", "1h 23m", "1d 5h", or "123d" from 100 days on.
pub fn format(seconds: u32, out: &mut [u8; 12]) -> &[u8] {
    let minutes = seconds / 60;
    let hours = minutes / 60;
    let days = hours / 24;
    let mut len = 0;
    let mut push = |value: u32, unit: u8, space: bool| {
        if space {
            out[len] = b' ';
            len += 1;
        }
        let mut digits = [0; 10];
        let mut count = 0;
        let mut value = value;
        loop {
            digits[count] = b'0' + (value % 10) as u8;
            count += 1;
            value /= 10;
            if value == 0 {
                break;
            }
        }
        for digit in digits[..count].iter().rev() {
            out[len] = *digit;
            len += 1;
        }
        out[len] = unit;
        len += 1;
    };
    if days >= 100 {
        push(days, b'd', false);
    } else if days >= 1 {
        push(days, b'd', false);
        push(hours % 24, b'h', true);
    } else if hours >= 1 {
        push(hours, b'h', false);
        push(minutes % 60, b'm', true);
    } else {
        push(minutes, b'm', false);
    }
    &out[..len]
}

#[cfg(test)]
mod tests {
    use super::*;

    fn started(now: u32) -> ReadingTimer {
        let mut timer = ReadingTimer::default();
        timer.start(Stats::default(), now);
        timer
    }

    fn run(timer: &mut ReadingTimer, from: u32, ms: u32, step: u32) -> u32 {
        let mut now = from;
        while now.wrapping_sub(from) < ms {
            now = now.wrapping_add(step);
            timer.tick(now);
        }
        now
    }

    #[test]
    fn record_matches_the_korean_firmware_bytes() {
        let stats = Stats {
            total_seconds: 0x0102_0304,
            session_count: 7,
        };
        let bytes = stats.encode();
        assert_eq!(
            bytes,
            [b'T', b'I', b'M', b'E', 1, 0, 0, 0, 4, 3, 2, 1, 7, 0, 0, 0]
        );
        assert_eq!(Stats::decode(&bytes), Some(stats));
        let mut wrong = bytes;
        wrong[4] = 2;
        assert_eq!(Stats::decode(&wrong), None);
        wrong = bytes;
        wrong[0] = b'X';
        assert_eq!(Stats::decode(&wrong), None);
        assert_eq!(Stats::decode(&bytes[..15]), None);
    }

    #[test]
    fn accumulates_across_clock_wrap_and_drops_large_gaps() {
        let start = u32::MAX - 1500;
        let mut timer = started(start);
        let now = run(&mut timer, start, 10_000, 500);
        assert_eq!(timer.stats().total_seconds, 10);
        // A 3 s gap (child screen) is not credited.
        timer.tick(now.wrapping_add(3000));
        assert_eq!(timer.stats().total_seconds, 10);
    }

    #[test]
    fn pauses_after_idle_and_resumes_on_input() {
        let mut timer = started(0);
        let now = run(&mut timer, 0, IDLE_TIMEOUT_MS + 60_000, 1000);
        assert_eq!(timer.stats().total_seconds, IDLE_TIMEOUT_MS / 1000 - 1);
        timer.notify_input(now);
        run(&mut timer, now, 5000, 1000);
        assert_eq!(timer.stats().total_seconds, IDLE_TIMEOUT_MS / 1000 + 4);
    }

    #[test]
    fn saves_every_five_minutes_and_on_stop() {
        let mut timer = started(0);
        let mut saves = 0;
        let mut now = 0;
        for _ in 0..(MIDSAVE_INTERVAL_MS / 1000) {
            now += 1000;
            timer.notify_input(now);
            if timer.tick(now) {
                saves += 1;
                timer.saved();
            }
        }
        assert_eq!(saves, 1);
        assert!(!timer.flush());
        assert!(timer.stop(now + 1000));
        assert_eq!(timer.stats().session_count, 1);
        assert!(!timer.tick(now + 2000));
    }

    #[test]
    fn short_sessions_keep_time_but_not_the_session_count() {
        let mut timer = started(0);
        let now = run(&mut timer, 0, 20_000, 1000);
        assert!(timer.stop(now));
        assert_eq!(
            timer.stats(),
            Stats {
                total_seconds: 20,
                session_count: 0
            }
        );
        let mut idle = started(0);
        assert!(!idle.stop(500));
    }

    #[test]
    fn reset_clears_and_persists_only_while_active() {
        let mut timer = started(0);
        run(&mut timer, 0, 40_000, 1000);
        assert!(timer.reset(40_000));
        assert_eq!(timer.stats(), Stats::default());
        assert!(!timer.stop(40_500));
        assert!(!timer.reset(41_000));
    }

    #[test]
    fn format_matches_reading_stats() {
        let mut out = [0; 12];
        assert_eq!(format(0, &mut out), b"0m");
        assert_eq!(format(45 * 60 + 59, &mut out), b"45m");
        assert_eq!(format(83 * 60, &mut out), b"1h 23m");
        assert_eq!(format(29 * 3600, &mut out), b"1d 5h");
        assert_eq!(format(100 * 86_400, &mut out), b"100d");
        assert_eq!(format(u32::MAX, &mut out), b"49710d");
    }
}
