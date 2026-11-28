// Drive the same Application::install(push) used when a Control Center swipe suspends Settings.
#[allow(dead_code)]
#[path = "APPLICATION_SOURCE"]
mod app;
use app::{Activity, Application, Services, Transition};
extern "C" {
    fn navigation_lock();
    fn navigation_unlock();
    fn child_observes_theme();
}
struct Guard;
impl Drop for Guard {
    fn drop(&mut self) {
        unsafe { navigation_unlock() }
    }
}
struct Host;
#[derive(Clone, Copy)]
struct Screen(bool);
impl Activity for Screen {
    type Target = bool;
    fn target(&self) -> bool {
        self.0
    }
    fn is_reader(&self) -> bool {
        false
    }
}
impl Services<Screen> for Host {
    type RenderGuard = Guard;
    type Result = ();
    fn render_lock(&self) -> Guard {
        unsafe { navigation_lock() };
        Guard
    }
    fn publish(&self, child: Option<bool>, _: u32) {
        if child == Some(true) {
            unsafe { child_observes_theme() };
        }
    }
    fn enter(&self, child: bool) {
        if child {
            unsafe { child_observes_theme() };
        }
    }
    fn before_screen_change(&self, _: bool) -> bool {
        true
    }
    fn clear_header(&self) {}
    fn exit(&self, _: bool) {
        unreachable!()
    }
    fn with_result(&self, _: bool, _: impl FnOnce(())) {
        unreachable!()
    }
    fn deliver_result(&self, _: bool, _: ()) {
        unreachable!()
    }
    fn home(&self) -> Option<Screen> {
        None
    }
    fn request_update(&self) {}
    fn missing_pop(&self) {
        unreachable!()
    }
    fn stack_allocation_failed(&self) {
        unreachable!()
    }
    fn prepare_sleep(&self, _: bool) {
        unreachable!()
    }
}
#[no_mangle]
pub extern "C" fn test_push(prepare: extern "C" fn()) {
    let app = Application::new();
    app.replace(Screen(false), &Host);
    prepare();
    app.queue(Transition::Push(Screen(true)));
    assert!(app.drain(&Host));
    assert_eq!(app.parent_count(), 1);
}
