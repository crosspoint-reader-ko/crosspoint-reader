"""Compile the native profile owner and exercise section entry via the production Rust push."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile-tools', type=Path, required=True, help='FBF-5 native profile build fixture')
    parser.add_argument('--source', type=Path, default=ROOT, help='initialized firmware and SDK checkout')
    args = parser.parse_args()
    src = args.source.resolve()
    with tempfile.TemporaryDirectory(prefix='section-entry-') as tmp:
        work = Path(tmp)
        fixture = work / 'fixture'
        shutil.copytree(args.profile_tools, fixture)
        sys.path.insert(0, str(fixture))
        from generate import generate
        generated = work / 'generated'
        generated.mkdir()
        generate(src, generated)
        platform = fixture/'stubs/platform.h'
        stub = platform.read_text().replace('void requestUpdate() {}', 'void requestUpdate() { initialUpdate(); }')
        platform.write_text('void initialUpdate();\nvoid failedEntryExit();\n' +
                            stub.replace('void finish() { std::abort(); }','void finish() { failedEntryExit(); }'))
        owners = generated/'owners.cpp'
        code = owners.read_text().replace('bool SettingsUiActivity::reserveCommands(uint16_t count) {',
            'bool SettingsUiActivity::reserveCommands(uint16_t count) {\n if (beforeArenaReservation(count)) return false;')
        assert code.count('beforeArenaReservation(count)') == 1
        owners.write_text('#include <cstdint>\nbool beforeArenaReservation(uint16_t);\n' +
                          code.replace('#include "workload.h"', (HERE/'SectionEntry.inc').read_text()))
        push = (HERE/'theme_push.rs').read_text().replace('APPLICATION_SOURCE',
                                                           str(src/'rust/crates/xp-ui/src/app/mod.rs'))
        (work/'push.rs').write_text(push)
        subprocess.run(['rustc','--edition=2021','--crate-type=staticlib',work/'push.rs','-o',work/'push.a'],check=True)
        with (fixture/'targets.cmake').open('a') as f:
            f.write(f'\ntarget_link_libraries(profile-X3 PRIVATE "{work}/push.a")\n')
        build = work/'build'
        subprocess.run(['cmake','-S',src/'test/text_golden','-B',build,'-G','Ninja',
            '-DCMAKE_BUILD_TYPE=Release',f'-DCMAKE_PROJECT_INCLUDE={fixture}/bootstrap.cmake',
            f'-DPROFILE_TOOLS={fixture}',f'-DPROFILE_GENERATED={generated}','-DPROFILE_BOARDS=X3',
            '-DXP_FFI_HOST_CARGO_ARGS=--offline'],check=True)
        subprocess.run(['cmake','--build',build,'-j8','--target','profile-X3'],check=True)
        subprocess.run([build/'profile-X3'],check=True,timeout=30)


if __name__ == '__main__':
    main()
