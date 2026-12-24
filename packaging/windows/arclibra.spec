# PyInstaller, run from the project root inside MSYS2 UCRT64
import os
root = os.path.abspath(".")
bin_ = os.path.join(os.environ["MINGW_PREFIX_WIN"], "bin")
share = os.path.join(os.environ["MINGW_PREFIX_WIN"], "share")
a = Analysis(
    [os.path.join(root, "packaging", "windows", "launch.py")], pathex=[root],
    binaries=[(os.path.join(bin_, "libpoppler-glib-8.dll"), "."), (os.path.join(bin_, "gdbus.exe"), "."),
              (os.path.join(root, "arclibra", "native", "*.dll"), "arclibra/native")],
    datas=[(os.path.join(root, "arclibra", "data"), "arclibra/data"),
           (os.path.join(share, "poppler"), "share/poppler")],
    hiddenimports=["arclibra.scanner", "arclibra.shelf", "arclibra.kindle", "arclibra.kindlebar", "arclibra.metadata",
                   "arclibra.pictures", "arclibra.formats.mobiedit", "arclibra.webview2", "arclibra.pdfview", "arclibra.formats.pdf",
                   "arclibra.formats.epub", "arclibra.formats.mobi", "gi.repository.GdkPixbuf", "gi.repository.PangoCairo",
                   "cairo", "gi._gi_cairo"],
    hooksconfig={"gi": {"module-versions": {"Gtk": "3.0", "Gdk": "3.0"}, "icons": ["Adwaita"], "themes": ["Adwaita"],
                        "languages": ["vi"]}},
    excludes=["tkinter", "arclibra.webview", "numpy", "PIL"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="ArcLibra", console=False,
          icon=os.path.join(root, "packaging", "windows", "arclibra.ico"),
          version=os.path.join(root, "build", "version.txt"))
COLLECT(exe, a.binaries, a.datas, name="ArcLibra")
