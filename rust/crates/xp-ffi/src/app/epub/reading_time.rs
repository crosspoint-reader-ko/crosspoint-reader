//! Per-book reading time in `<book cache>/reading_stats.bin`; policy is `xp_ui::reader::reading_timer`.
use super::{storage::FileMode, EpubSession, ResourceAccess};
use xp_ui::reader::reading_timer::{Stats, FILE_NAME, FILE_SIZE};

impl EpubSession {
    fn reading_now(&self) -> u32 {
        unsafe { (self.runtime.now_ms)() }
    }

    // After a successful load, so the cache directory exists.
    pub(super) fn start_reading_time(&self, access: &ResourceAccess<'_>) {
        let stats = self
            .cache_path(access, FILE_NAME)
            .and_then(|path| {
                let file = self.open_file(access, &path, FileMode::Read)?;
                let mut bytes = [0; FILE_SIZE];
                (file.read(&mut bytes) == FILE_SIZE as i32)
                    .then(|| Stats::decode(&bytes))
                    .flatten()
            })
            .unwrap_or_default();
        let now = self.reading_now();
        self.model(|state| state.reading_timer.start(stats, now));
    }

    fn save_reading_time(&self, access: &ResourceAccess<'_>) {
        let bytes = self.model(|state| state.reading_timer.stats()).encode();
        let written = self
            .cache_path(access, FILE_NAME)
            .and_then(|path| self.open_file(access, &path, FileMode::Write))
            .is_some_and(|file| file.write(&bytes) == FILE_SIZE as u32);
        if written {
            self.model(|state| state.reading_timer.saved());
        } else {
            self.loop_log_at(1, b"RTIM", &[b"Failed to save reading time"]);
        }
    }

    pub(super) fn tick_reading_time(&self) {
        let now = self.reading_now();
        if self.model(|state| state.reading_timer.tick(now)) {
            let access = self.lock_resources();
            self.save_reading_time(&access);
        }
    }

    pub(super) fn note_reading_input(&self) {
        let now = self.reading_now();
        self.model(|state| state.reading_timer.notify_input(now));
    }

    // Exit: the book is still loaded.
    pub(super) fn stop_reading_time(&self, access: &ResourceAccess<'_>) {
        let now = self.reading_now();
        if self.model(|state| state.reading_timer.stop(now)) {
            self.save_reading_time(access);
        }
    }

    // Sleep may run under the caller's resource lock, so never block on it here.
    pub(in crate::app) fn flush_reading_time(&self) {
        if self.model(|state| state.reading_timer.flush()) {
            if let Some(access) = self.try_resources() {
                self.save_reading_time(&access);
            }
        }
    }

    pub(super) fn reset_reading_time(&self) {
        let now = self.reading_now();
        if self.model(|state| state.reading_timer.reset(now)) {
            let access = self.lock_resources();
            self.save_reading_time(&access);
        }
    }

    pub(super) fn reading_seconds(&self) -> u32 {
        self.model(|state| state.reading_timer.stats().total_seconds)
    }
}
