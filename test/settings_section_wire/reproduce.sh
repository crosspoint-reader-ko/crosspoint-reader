#!/usr/bin/env bash
# Rebuild the host profiles and recapture all workloads using the delivered firmware images.
set -euo pipefail
bundle=${FBF5_BUNDLE:-$(cd "$(dirname "$0")/.." && pwd)}
repo=$(pwd -P)
: "${FBF_EVIDENCE:?Set FBF_EVIDENCE to the evidence round containing render-lab and harness.}"
: "${FBF5_OUT:?Set FBF5_OUT to an unused output path with space for the emulator cards.}"
test ! -e "$FBF5_OUT"
mkdir -p "$FBF5_OUT/compose-locks"
export FBF5_OUT="$(cd "$FBF5_OUT" && pwd -P)"
export EINK_QEMU_LOCKS="$FBF5_OUT/compose-locks" PYTHONDONTWRITEBYTECODE=1
export CARGO_BUILD_JOBS=4 CMAKE_BUILD_PARALLEL_LEVEL=4 PLATFORMIO_RUN_JOBS=4
tip=$(git rev-parse HEAD)
base=5abe77cf4588209f01376a3931a2913fc245e494
cli="$FBF_EVIDENCE/harness/tools/eink-qemu-0.9.1-133cc530"
archive="$bundle/archive"
gates="$FBF5_OUT/gates"
pins="$FBF5_OUT/build-pins"
reuse_base=${FBF5_REUSE_BASE:-}
python3 - "$bundle" "$tip" <<'PY'
import json, sys
from pathlib import Path
record = json.loads((Path(sys.argv[1])/'build-pins/c3/release.json').read_text())
assert record['source'] == sys.argv[2], (record['source'], sys.argv[2])
PY
python3 "$archive/test_archive.py" "$repo"
python3 "$repo/test/ui_settings/test_section_bands.py" --profile-tools "$bundle/measurements/profiles/tools"
python3 "$bundle/measurements/profiles/tools/build.py" --repo "$repo" --out "$gates/profiles" --build-pins "$FBF5_OUT/profile-build-pins" --jobs 4
mkdir -p "$pins"
python3 "$archive/collect_profile_pins.py" "$FBF5_OUT/profile-build-pins" "$pins/profile-builds.json"
mkdir -p "$gates/pins"
cp "$pins/profile-builds.json" "$gates/pins/"
for board in c3 x4pro picco; do
  roles=(base release)
  if test "$board" = c3; then roles+=(compare); fi
  for role in "${roles[@]}"; do
    source="$tip"
    if test "$role" = base; then source="$base"; fi
    python3 "$bundle/tools/images.py" "$board" "$role" "$source" "$bundle/measurements/images/$board/$role"
    # Anchor member and flash hashes to the delivered build. Only the capture path moves.
    python3 - "$bundle/build-pins/$board/$role.json" "$gates/images/$board/$role" "$pins/$board/$role.json" "$gates/pins/$board/$role.json" <<'PY'
import json, sys
from pathlib import Path
source, image, dest, captured = map(Path, sys.argv[1:])
pin = json.loads(source.read_text())
pin['recorded_image'] = str(image.resolve())
assert pin == json.loads(captured.read_text()), (source, captured)
dest.parent.mkdir(parents=True, exist_ok=True)
with dest.open('x') as stream:
    json.dump(pin, stream, indent=2)
    stream.write('\n')
PY
  done
done
if test -n "$reuse_base"; then
  python3 "$repo/test/settings_section_wire/reuse_base.py" "$reuse_base" "$gates" "$pins"
else
  for trial in 1 2 3; do
    FBF5_CLOCK_REPEAT="$trial" python3 "$bundle/tools/capture.py" base clock
  done
fi
# Record load for every capture. Run one emulator at a time.
for case_name in $(PYTHONPATH="$archive" python3 -c 'from layout import CASES; print("x4pro-settled", *(c for c in CASES if c != "x4pro-settled"))'); do
  for role in base release; do
    if test "$role" = base && test -n "$reuse_base"; then continue; fi
    printf '%s %s ' "$case_name" "$role"
    uptime
    python3 "$bundle/tools/capture.py" "$role" "$case_name"
  done
  if test "$case_name" = x4pro-settled; then
    python3 "$archive/admit_run.py" "$gates" "$case_name" release "$gates/runs/$case_name/release" --repo "$repo" --candidate "$tip" --check-only
  fi
done
python3 "$bundle/tools/capture.py" compare c3 --jobs 1
for role in base release; do
  if test "$role" = base && test -n "$reuse_base"; then continue; fi
  for case_name in all-six footnotes clock x4pro-sections x4pro-settled picco-sections; do
    python3 "$bundle/tools/symbolize.py" "$case_name" "$role"
  done
done
python3 "$archive/package.py" "$gates" --dest "$FBF5_OUT/measurements" --repo "$repo" --candidate "$tip" --pins "$pins" --cli "$cli"
python3 "$archive/verify_committed.py" "$FBF5_OUT/measurements" --repo "$repo" --candidate "$tip" --pins "$pins" --cli "$cli"
