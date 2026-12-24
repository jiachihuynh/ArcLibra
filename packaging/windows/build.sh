#!/bin/bash
# Build dist/ArcLibra on Windows, inside an MSYS2 UCRT64 shell. `build.sh native` stops after the DLLs.
set -e
cd "$(dirname "$0")/../.."
mkdir -p build dist
sdk=1.0.2903.40
if [ ! -d build/webview2 ]; then
  curl -fsSL -o build/webview2.zip "https://www.nuget.org/api/v2/package/Microsoft.Web.WebView2/$sdk"
  mkdir build/webview2 && (cd build/webview2 && bsdtar -xf ../webview2.zip)
fi
inc=build/webview2/build/native/include
python packaging/windows/iids.py $inc/WebView2.h build/webview2_iids.h
gcc -O2 -shared -s -o arclibra/native/palmdoc.dll arclibra/native/palmdoc.c -static-libgcc
g++ -O2 -std=c++17 -shared -s -static -I$inc -Ibuild -o arclibra/native/webview2.dll arclibra/native/webview2.cpp \
  -lole32 -lshlwapi -luuid -luser32
g++ -O2 -std=c++17 -shared -s -static -o arclibra/native/wpd.dll arclibra/native/wpd.cpp -lole32 -luuid
cp build/webview2/build/native/x64/WebView2Loader.dll arclibra/native/
[ "$1" = native ] && exit 0
export MINGW_PREFIX_WIN=$(cygpath -m "$MINGW_PREFIX")
version=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' arclibra/__init__.py)
cat > build/version.txt <<V
VSVersionInfo(ffi=FixedFileInfo(filevers=(${version//./,},0), prodvers=(${version//./,},0)),
  kids=[StringFileInfo([StringTable('040904B0', [StringStruct('FileDescription', 'ArcLibra'),
  StringStruct('ProductName', 'ArcLibra'), StringStruct('FileVersion', '$version'), StringStruct('ProductVersion', '$version')])]),
  VarFileInfo([VarStruct('Translation', [1033, 1200])])])
V
python -m PyInstaller --noconfirm --distpath dist --workpath build/pyinstaller packaging/windows/arclibra.spec
