"""Run the shared prepared-text guard with live rows from all six native section owners."""
import argparse
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile-tools', type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(args.profile_tools.resolve()))
    from build import SDK, unpack
    from generate import generate
    with tempfile.TemporaryDirectory(prefix='fbf5-section-bands-') as tmp:
        work = Path(tmp)
        source = work / 'source'
        unpack(ROOT, subprocess.check_output(
            ['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(), source)
        unpack(ROOT / 'freeink-sdk', SDK, source / 'freeink-sdk')
        for relative in ('BandComparison.h', 'ChromeFixture.cpp'):
            # Also permit checking a local test change before its commit.
            shutil.copyfile(ROOT / 'test/text_golden' / relative, source / 'test/text_golden' / relative)
        generated = work / 'generated'
        generated.mkdir()
        generate(source, generated)
        owners = generated / 'owners.cpp'
        code = owners.read_text()
        # The profile owner supplies the scene and its production row callbacks. The
        # shared ChromeFixture supplies the instrumented presentation and full-paint oracle.
        definition = runpy.run_path(str(source / 'test/reader_lifecycle/extract.py'))['definition']
        chrome_status = definition(code, 'void BaseTheme::applyHeaderStatus(')
        code = code.replace(chrome_status, '').replace('drawHintLabel', 'profileDrawHintLabel')
        code = code.replace('#include "platform.h"', '#include "platform.h"\n#undef XP_FBF_COMPARE\n#define XP_FBF_COMPARE 0')
        owners.write_text(code.replace('#include "workload.h"', (HERE / 'SectionBands.inc').read_text()))
        fixture = work / 'tools'
        shutil.copytree(args.profile_tools, fixture)
        targets = fixture / 'targets.cmake'
        cmake = targets.read_text()
        cmake = cmake[cmake.index('foreach(board'):]
        cmake = cmake.replace('${PROFILE_TOOLS}/allocator.cpp', '')
        cmake = cmake.replace('${render_sources}', '${TEXT_GOLDEN_SOURCES} ${INSTRUMENTED}/RustUiRenderer.cpp')
        cmake = cmake.replace('BEFORE PRIVATE ${PROFILE_GENERATED}', 'BEFORE PRIVATE ${INSTRUMENTED} ${PROFILE_GENERATED}')
        targets.write_text(cmake.replace('PRIVATE xp_ffi_host', 'PRIVATE simple_compare_host ScreenBandChromeX3'))
        build = work / 'build'
        subprocess.run(['cmake', '-S', source / 'test/text_golden', '-B', build, '-G', 'Ninja',
                        '-DCMAKE_BUILD_TYPE=Release', f'-DCMAKE_PROJECT_INCLUDE={fixture}/bootstrap.cmake',
                        f'-DPROFILE_TOOLS={fixture}', f'-DPROFILE_GENERATED={generated}', '-DPROFILE_BOARDS=X3',
                        '-DXP_FFI_HOST_CARGO_ARGS=--offline'], check=True)
        subprocess.run(['cmake', '--build', build, '-j4', '--target', 'profile-X3'], check=True)
        subprocess.run([build / 'profile-X3'], check=True)


if __name__ == '__main__':
    main()
