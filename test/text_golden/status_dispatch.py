"""Compile the actual status dispatch without app-test; pixel tests cover its composer."""
from pathlib import Path
import argparse
import subprocess
import tempfile

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('root', type=Path)
a = p.parse_args()
src = (a.root / 'rust/crates/xp-ffi/src/app/epub/view_values.rs').read_text()
def method(name, src=src):
    start = src.rindex('\n', 0, src.index('fn ' + name + '(')) + 1
    brace = src.index('{', start)
    depth = 1
    end = brace + 1
    while depth:
        depth += (src[end] == '{') - (src[end] == '}')
        end += 1
    return src[start:end]
code = r'''
#![allow(dead_code)]
use std::{cell::{Cell, RefCell}, marker::PhantomData, mem::MaybeUninit};
#[derive(Clone, Copy, Default, Debug, PartialEq)]
struct Facts { marker: u32 }
mod app_abi {
    #[derive(Clone, Copy, Debug, PartialEq)]
    pub struct Text(pub &'static [u8]);
}
mod abi {
    use super::app_abi::Text;
    #[derive(Clone, Copy, Debug, PartialEq)]
    pub struct XpEpubStatus {
        pub title: Text, pub bookmarked: u8, pub building: u8,
        pub page: i32, pub pages: i32, pub book_progress: f32, pub y_offset: i32,
    }
}
thread_local! {
    static READS: Cell<usize> = const { Cell::new(0) };
    static PAINT: RefCell<Vec<(Facts, abi::XpEpubStatus)>> = const { RefCell::new(Vec::new()) };
}
mod status_paint {
    pub unsafe fn paint(f: &super::Facts, value: &super::abi::XpEpubStatus) {
        super::PAINT.with(|p| p.borrow_mut().push((*f, *value)));
    }
}
unsafe extern "C" fn facts(out: *mut Facts, _: bool) -> bool {
    READS.with(|n| n.set(n.get()+1));
    out.write(Facts { marker: 0x1357 });
    true
}
struct Leaves { status_facts: unsafe extern "C" fn(*mut Facts, bool) -> bool }
struct ResourceAccess<'a>(PhantomData<&'a ()>);
struct State { bookmarked: bool }
struct ReaderSection;
impl ReaderSection { unsafe fn building(section: bool) -> bool { section } }
mod dispatch {
    use super::*;
    struct Session { leaves: Leaves, section_value: Option<bool>, bookmarked: bool, value: abi::XpEpubStatus }
    impl Session {
        fn model<T>(&self, f: impl FnOnce(&State) -> T) -> T { f(&State { bookmarked: self.bookmarked }) }
        fn section(&self, _: &ResourceAccess<'_>) -> Option<bool> { self.section_value }
        fn with_status(&self, access: &ResourceAccess<'_>, draw: &mut impl FnMut(&Facts, &abi::XpEpubStatus)) {
            let mut facts = MaybeUninit::uninit();
            assert!(self.status_facts(&mut facts, false));
            self.paint_status_title(access, unsafe { facts.assume_init_ref() }, &self.value, app_abi::Text(b"replacement"), draw);
        }
        METHODS
    }
    #[test]
    fn shipping_facts_and_direct_paint_preserve_values() {
        for (section, bookmark) in [(None, false), (Some(false), true), (Some(true), false)] {
            READS.with(|n| n.set(0)); PAINT.with(|p| p.borrow_mut().clear());
            let value = abi::XpEpubStatus { title: app_abi::Text(b"old"), bookmarked: 99, building: 99, page: 2, pages: 37, book_progress: 5.5, y_offset: -3 };
            let session = Session { leaves: Leaves { status_facts: facts }, section_value: section, bookmarked: bookmark, value };
            session.render_status_bar(&ResourceAccess(PhantomData));
            assert_eq!(READS.with(Cell::get), 1);
            PAINT.with(|p| {
                let p = p.borrow(); assert_eq!(p.len(), 1);
                assert_eq!(p[0].0, Facts { marker: 0x1357 });
                assert_eq!(p[0].1, abi::XpEpubStatus { title: app_abi::Text(b"replacement"), bookmarked: u8::from(bookmark), building: u8::from(section == Some(true)), ..value });
            });
        }
    }
}
'''.replace('METHODS', '\n'.join(method(name) for name in ('status_facts', 'paint_status_title', 'render_status_bar')))
render = (a.root / 'rust/crates/xp-ffi/src/app/epub/render.rs').read_text()
code += r'''
mod publication {
    use std::cell::{Cell, RefCell};
    mod renderer {
        pub type StatusPainter<'a> = dyn Fn(&mut u8) -> bool + 'a;
    }
    mod status_paint {
        pub unsafe fn paint_target(facts: &u8, _: &(), target: &mut u8, _: bool) -> bool {
            *target = *facts;
            true
        }
    }
    struct Session {
        sample: Cell<u8>,
        fresh: Cell<bool>,
        published: RefCell<Vec<(Option<i32>, bool, u8)>>,
    }
    struct Access<'a> { owner: &'a Session }
    impl Session {
        fn sample_status(&self, _: &Access<'_>, cached_only: bool, publish: impl FnOnce(Option<i32>, bool, u8),
                         draw: &mut impl FnMut(&u8, &())) -> bool {
            let n = self.sample.get() + 1;
            self.sample.set(n);
            if cached_only && !self.fresh.get() { return false; }
            publish(Some(i32::from(n)), true, n);
            draw(&n, &());
            true
        }
        fn publish_status(&self, percent: Option<i32>, shown: bool, note: u8) {
            self.published.borrow_mut().push((percent, shown, note));
        }
    }
    mod context {
        use super::*;
        pub(super) struct Context<'a> { pub(super) access: &'a Access<'a> }
        impl Context<'_> { METHOD }
    }
    #[test]
    fn refused_sample_publishes_neither_progress_nor_radio_note() {
        let session = Session { sample: Cell::new(0), fresh: Cell::new(true), published: RefCell::new(Vec::new()) };
        let access = Access { owner: &session };
        let ctx = context::Context { access: &access };
        let mut scratch = 0;
        assert!(!ctx.with_status_painter(true, |paint| { assert!(paint(&mut scratch)); false }));
        assert!(session.published.borrow().is_empty());
        assert_eq!(scratch, 1);
        let mut visible = 0;
        assert!(ctx.with_status_painter(false, |paint| paint(&mut visible)));
        assert_eq!(visible, 2);
        assert_eq!(*session.published.borrow(), [(Some(2), true, 2)]);
        assert!(ctx.with_status_painter(true, |paint| paint(&mut visible)));
        session.fresh.set(false);
        assert!(!ctx.with_status_painter(true, |_| panic!("stale cache reached admission")));
        assert_eq!(visible, 3);
        assert_eq!(*session.published.borrow(), [(Some(2), true, 2), (Some(3), true, 3)]);
    }
}
'''.replace('METHOD', 'pub(super) ' + method('with_status_painter', render).lstrip())
with tempfile.TemporaryDirectory(prefix='status-shipping-') as directory:
    root = Path(directory)
    source = root / 'dispatch.rs'
    source.write_text(code)
    binary = root / 'dispatch'
    subprocess.run(['rustc', '--edition=2021', '--test', '-Dwarnings', str(source), '-o', str(binary)], check=True)
    subprocess.run([str(binary)], check=True)
