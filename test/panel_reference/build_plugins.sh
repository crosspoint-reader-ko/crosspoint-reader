#!/bin/sh
# Usage: sh build_plugins.sh /path/to/eink-qemu /path/to/output
set -eu
qemu=${1:?expected the eink-qemu source directory}
out=${2:?expected the output directory}
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
source=$qemu/contrib/plugins/heaptrace.c
python3 - "$source" <<'PY'
import hashlib
from pathlib import Path
import sys

expected = "eb576d66586b22427a52555e9f0cba38446d5cf3b5b5d8ff2c2b20ae45aacbc2"
if hashlib.sha256(Path(sys.argv[1]).read_bytes()).hexdigest() != expected:
    sys.exit("expected heaptrace.c from eink-qemu d1b24a5f")
PY
mkdir -p "$out"
patch -o "$out/heaptrace.c" "$source" < "$here/heaptrace.patch"
case $(uname -s) in
  Darwin) set -- -bundle -undefined dynamic_lookup ;;
  *) set -- -shared -fPIC ;;
esac
for plugin in wire heap; do
  if [ "$plugin" = wire ]; then source=$here/wire.c; else source=$out/heaptrace.c; fi
  "${CC:-cc}" "$@" -I"$qemu/include/plugins" $(pkg-config --cflags glib-2.0) "$source" \
    $(pkg-config --libs glib-2.0) -o "$out/$plugin.so"
done
