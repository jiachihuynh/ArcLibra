"""EPUB / MOBI / AZW3 reader on Microsoft Edge WebView2 (Windows 10 and 11)."""
import ctypes as C
import json
import os
import re
import webbrowser
from ctypes import c_double, c_int, c_uint, c_void_p, c_wchar_p

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

from .library import data_dir  # noqa: E402
from .webreader import SCRIPT, THEMES, ReaderBase, stylesheet  # noqa: E402

_NATIVE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "native")
_EVENT = C.CFUNCTYPE(None, c_int, c_int, c_wchar_p)
_RESOURCE = C.CFUNCTYPE(None, c_void_p, c_wchar_p)
_NAVIGATE = C.CFUNCTYPE(c_int, c_wchar_p, c_int)
READY, FAILED, MESSAGE, RESULT, CRASH = range(5)
# Books must never reach the network: dead proxy on top of the request filter and the CSP.
_ARGUMENTS = ("--proxy-server=http://127.0.0.1:9 --disable-background-networking --disable-component-update "
              "--disable-features=msSmartScreenProtection")


def _library():
    lib = C.CDLL(os.path.join(_NATIVE, "webview2.dll"))
    for name, res, *args in (
            ("wv_create", c_void_p, c_void_p, c_wchar_p, c_wchar_p, c_wchar_p, _EVENT, _RESOURCE, _NAVIGATE),
            ("wv_respond", None, c_void_p, C.c_char_p, c_uint, c_int, c_wchar_p),
            ("wv_place", None, c_void_p, c_int, c_int, c_int, c_int, c_int), ("wv_moved", None, c_void_p),
            ("wv_load", None, c_void_p, c_wchar_p), ("wv_back", None, c_void_p), ("wv_zoom", None, c_void_p, c_double),
            ("wv_background", None, c_void_p, c_int, c_int, c_int), ("wv_eval", None, c_void_p, c_wchar_p, c_int),
            ("wv_focus", None, c_void_p, c_int), ("wv_destroy", None, c_void_p)):
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = res, args
    return lib


def _hwnd(gdk_window):
    """Native handle of a GdkWindow."""
    capsule = C.pythonapi.PyCapsule_GetPointer
    capsule.restype, capsule.argtypes = c_void_p, [C.py_object, C.c_char_p]
    gdk = C.CDLL("libgdk-3-0.dll")
    gdk.gdk_win32_window_get_handle.restype, gdk.gdk_win32_window_get_handle.argtypes = c_void_p, [c_void_p]
    return gdk.gdk_win32_window_get_handle(capsule(gdk_window.__gpointer__, None))


class WebReader(Gtk.DrawingArea, ReaderBase):
    """Placeholder widget; the browser is a native child window kept on top of it."""

    origin, source = "http://b{}.arc.invalid", "'self'"      # never resolved: every request is answered here

    def __init__(self, settings):
        Gtk.DrawingArea.__init__(self)
        self._init_reader(settings)
        self._lib, self._web, self._ready, self._failed = _library(), None, False, False
        self._queue, self._results, self._next = [], {}, 0
        self._place_timer = 0
        self._callbacks = _EVENT(self._on_event), _RESOURCE(self._on_resource), _NAVIGATE(self._on_navigate)
        self.connect("hierarchy-changed", lambda *_: self._create())
        for signal in ("size-allocate", "map", "unmap"):
            self.connect(signal, lambda *_: self._place_soon())

    def _create(self):
        top = self.get_toplevel()
        if self._web or not top.is_toplevel():
            return
        top.realize()
        os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = _ARGUMENTS
        self._top = top
        self._web = self._lib.wv_create(_hwnd(top.get_window()), os.path.join(_NATIVE, "WebView2Loader.dll"),
                                        os.path.join(data_dir(), "webview2"), SCRIPT, *self._callbacks)
        top.connect("configure-event", lambda *_: self._lib.wv_moved(self._web))
        top.connect("button-press-event", lambda *_: self.release_focus())
        top.connect("destroy", lambda *_: self._lib.wv_destroy(self._web))
        self._place_soon()

    def _place_soon(self):
        if not self._place_timer:
            self._place_timer = GLib.idle_add(self._place, priority=GLib.PRIORITY_HIGH_IDLE)

    def _place(self):
        self._place_timer = 0
        if self._web:
            a, f = self.get_allocation(), self.get_scale_factor()
            x, y = self.translate_coordinates(self._top, 0, 0) or (0, 0)
            self._lib.wv_place(self._web, x * f, y * f, a.width * f, a.height * f, self.get_mapped())
        return False

    # -- engine ------------------------------------------------------------
    def _do(self, fn, *args):
        """Call the browser now, or as soon as it has started."""
        if self._ready:
            fn(self._web, *args)
        elif self._failed:
            self._explain()
        else:
            self._queue.append((fn, args))

    def _explain(self):
        self.on_error("Máy chưa có Microsoft Edge WebView2 Runtime nên chưa hiển thị được sách này. "
                      "Tải miễn phí tại go.microsoft.com/fwlink/p/?LinkId=2124703 rồi mở lại ArcLibra.")

    def _on_event(self, kind, id_, text):
        if kind == READY:
            self._ready = True
            self.apply_settings()
            for fn, args in self._queue:
                fn(self._web, *args)
            self._queue.clear()
            self._place_soon()
        elif kind == FAILED:
            print("WebView2 failed:", text)
            self._failed = True
            if self.book:
                self._explain()
        elif kind == MESSAGE:
            GLib.idle_add(lambda: self._message(text) and False)
        elif kind == RESULT:
            GLib.idle_add(lambda: self._results.pop(id_)(json.loads(text)) and False)
        elif kind == CRASH:
            self._crashed()

    def _on_resource(self, request, uri):
        data, mime = self.resource(uri)
        inside = bool(self.book) and uri.startswith(self.base + "/")
        if mime == "text/html":
            mime = "text/html; charset=utf-8"
            # Chromium has no user style sheets; a cascade layer gives "!important" the same rank.
            style = f"<style data-arc>{self._css()}</style>".encode()
            data = re.sub(rb"^\s*(<!DOCTYPE[^>]*>)?", lambda m: m[0] + style, data, count=1, flags=re.I)
        self._lib.wv_respond(request, bytes(data), len(data), 200 if inside else 403,
                             f"Content-Type: {mime}\r\nContent-Security-Policy: {self.csp}\r\nCache-Control: no-store")

    def _on_navigate(self, uri, clicked):
        if uri == "about:blank" or self.is_chapter(uri):
            return 1
        if clicked and uri.startswith(("http://", "https://", "mailto:")) and ".arc.invalid" not in uri:
            GLib.idle_add(lambda: webbrowser.open(uri) and False)
        return 0

    def _load(self, url):
        self._do(self._lib.wv_load, url)

    def _js(self, code):
        self._do(self._lib.wv_eval, code, 0)

    def snippet(self, callback):
        self._next += 1
        self._results[self._next] = lambda value: callback(value if isinstance(value, str) else "")
        self._do(self._lib.wv_eval, "arc.snippet()", self._next)

    def history_back(self):
        self._do(self._lib.wv_back)          # leaving this book is refused by _on_navigate

    def release_focus(self):
        if self._web:
            self._lib.wv_focus(self._web, 0)

    # -- appearance --------------------------------------------------------
    def _css(self):
        s = dict(self.settings)
        s["width"] = s["width"] / s["zoom"]      # only the text grows, the column keeps its width
        return ("html { font-family: Cambria, 'Times New Roman', serif; }\n@layer arclibra {\n" + stylesheet(s) + "}").replace("</", "<\\/")

    def apply_settings(self):
        if not self._ready:
            return
        self._lib.wv_zoom(self._web, self.settings["zoom"])
        color = THEMES[self.settings["theme"]][0]
        self._lib.wv_background(self._web, *(int(color[i:i + 2], 16) for i in (1, 3, 5)))
        if self._loaded_path:
            self._js(f"arc.css({json.dumps(self._css())})")

    def open(self, book, location=""):
        super().open(book, location)
        self._place_soon()
        if self._web:
            self._lib.wv_focus(self._web, 1)

    def close(self):
        self._close_book()
        self._load("about:blank")
