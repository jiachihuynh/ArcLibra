#!/bin/sh
# Chạy ArcLibra trực tiếp từ mã nguồn.
here=$(dirname "$(readlink -f "$0")")
so="$here/arclibra/native/palmdoc.so"
[ -e "$so" ] || ! command -v gcc >/dev/null || gcc -O2 -shared -fPIC -o "$so" "$here/arclibra/native/palmdoc.c"
PYTHONSAFEPATH=1 PYTHONPATH="$here" exec /usr/bin/python3 -m arclibra "$@"
