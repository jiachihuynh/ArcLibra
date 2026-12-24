"""PDF access through poppler-glib (ctypes, no extra packages)."""
import ctypes as C
import os
from ctypes import POINTER, byref, c_char_p, c_double, c_int, c_uint32, c_void_p
from pathlib import Path

import cairo

from . import BookError, PasswordRequired, display_name


class _Rect(C.Structure):
    _fields_ = [(n, c_double) for n in ("x1", "y1", "x2", "y2")]


class _GList(C.Structure):
    pass


_GList._fields_ = [("data", c_void_p), ("next", POINTER(_GList)), ("prev", POINTER(_GList))]


class _GError(C.Structure):
    _fields_ = [("domain", c_uint32), ("code", c_int), ("message", c_char_p)]


class _Dest(C.Structure):
    _fields_ = [("type", c_int), ("page", c_int), ("left", c_double), ("bottom", c_double), ("right", c_double),
                ("top", c_double), ("zoom", c_double), ("named", c_char_p)]


class _Action(C.Structure):
    _fields_ = [("type", c_int), ("title", c_char_p), ("dest", POINTER(_Dest))]


class _Link(C.Structure):
    _fields_ = [("area", _Rect), ("action", POINTER(_Action))]


_NAMED, _GOTO_DEST, _GOTO_URI = 9, 2, 5

try:
    _p, _g, _o, _c = (C.CDLL(n) for n in (
        ("libpoppler-glib-8.dll", "libglib-2.0-0.dll", "libgobject-2.0-0.dll", "libcairo-2.dll") if os.name == "nt" else
        ("libpoppler-glib.so.8", "libglib-2.0.so.0", "libgobject-2.0.so.0", "libcairo.so.2")))
except OSError as _e:
    raise BookError("Thiếu thư viện đọc PDF. Cài gói libpoppler-glib8t64 (hoặc libpoppler-glib8).") from _e


def _sig(lib, name, res, *args):
    fn = getattr(lib, name)
    fn.restype, fn.argtypes = res, list(args)
    return fn


_new = _sig(_p, "poppler_document_new_from_file", c_void_p, c_char_p, c_char_p, POINTER(POINTER(_GError)))
_n_pages = _sig(_p, "poppler_document_get_n_pages", c_int, c_void_p)
_get_page = _sig(_p, "poppler_document_get_page", c_void_p, c_void_p, c_int)
_title = _sig(_p, "poppler_document_get_title", c_void_p, c_void_p)
_author = _sig(_p, "poppler_document_get_author", c_void_p, c_void_p)
_find_dest = _sig(_p, "poppler_document_find_dest", POINTER(_Dest), c_void_p, c_char_p)
_dest_free = _sig(_p, "poppler_dest_free", None, POINTER(_Dest))
_page_size = _sig(_p, "poppler_page_get_size", None, c_void_p, POINTER(c_double), POINTER(c_double))
_render = _sig(_p, "poppler_page_render", None, c_void_p, c_void_p)
_get_text = _sig(_p, "poppler_page_get_text", c_void_p, c_void_p)
_find_text = _sig(_p, "poppler_page_find_text", POINTER(_GList), c_void_p, c_char_p)
_rect_free = _sig(_p, "poppler_rectangle_free", None, c_void_p)
_sel_text = _sig(_p, "poppler_page_get_selected_text", c_void_p, c_void_p, c_int, POINTER(_Rect))
_sel_region = _sig(_p, "poppler_page_get_selection_region", POINTER(_GList), c_void_p, c_double, c_int, POINTER(_Rect))
_links = _sig(_p, "poppler_page_get_link_mapping", POINTER(_GList), c_void_p)
_links_free = _sig(_p, "poppler_page_free_link_mapping", None, POINTER(_GList))
_iter_new = _sig(_p, "poppler_index_iter_new", c_void_p, c_void_p)
_iter_child = _sig(_p, "poppler_index_iter_get_child", c_void_p, c_void_p)
_iter_action = _sig(_p, "poppler_index_iter_get_action", POINTER(_Action), c_void_p)
_iter_next = _sig(_p, "poppler_index_iter_next", c_int, c_void_p)
_iter_free = _sig(_p, "poppler_index_iter_free", None, c_void_p)
_action_free = _sig(_p, "poppler_action_free", None, POINTER(_Action))
_g_free = _sig(_g, "g_free", None, c_void_p)
_list_free = _sig(_g, "g_list_free", None, POINTER(_GList))
_error_free = _sig(_g, "g_error_free", None, POINTER(_GError))
_unref = _sig(_o, "g_object_unref", None, c_void_p)
_surf_new = _sig(_c, "cairo_image_surface_create_for_data", c_void_p, c_void_p, c_int, c_int, c_int, c_int)
_surf_finish = _sig(_c, "cairo_surface_finish", None, c_void_p)
_surf_destroy = _sig(_c, "cairo_surface_destroy", None, c_void_p)
_cr_new = _sig(_c, "cairo_create", c_void_p, c_void_p)
_cr_scale = _sig(_c, "cairo_scale", None, c_void_p, c_double, c_double)
_cr_destroy = _sig(_c, "cairo_destroy", None, c_void_p)


def _string(ptr):
    if not ptr:
        return ""
    s = C.string_at(ptr).decode("utf-8", "replace")
    _g_free(ptr)
    return s


def _walk(lst):
    node = lst
    while node:
        yield node.contents.data
        node = node.contents.next


class PdfDocument:
    """Not thread-safe: use one instance per thread."""

    def __init__(self, path, password=None):
        self._doc = None
        self.path, self.password = path, password
        err = POINTER(_GError)()
        self._doc = _new(Path(path).absolute().as_uri().encode(), password.encode() if password else None, byref(err))
        if not self._doc:
            code = err.contents.code if err else 0
            if err:
                _error_free(err)
            if code == 1:
                raise PasswordRequired("File PDF này cần mật khẩu.")
            raise BookError("File PDF bị hỏng hoặc chưa tải xong.")
        self.n_pages = _n_pages(self._doc)
        if self.n_pages < 1:
            raise BookError("File PDF không có trang nào.")
        self.title = _string(_title(self._doc)).strip() or display_name(path)
        self.author = _string(_author(self._doc)).strip()

    def __del__(self):
        if self._doc:
            _unref(self._doc)
            self._doc = None

    def _with_page(self, i, fn, default=None):
        page = _get_page(self._doc, i)
        if not page:
            return default
        try:
            return fn(page)
        finally:
            _unref(page)

    def page_size(self, i):
        def size(page):
            w, h = c_double(), c_double()
            _page_size(page, byref(w), byref(h))
            return max(1.0, w.value), max(1.0, h.value)
        return self._with_page(i, size, (595.0, 842.0))

    def render(self, i, scale):
        w, h = self.page_size(i)
        pw, ph = max(1, round(w * scale)), max(1, round(h * scale))
        buf = bytearray(b"\xff") * (pw * ph * 4)

        def draw(page):
            raw = (C.c_char * len(buf)).from_buffer(buf)
            surf = _surf_new(C.addressof(raw), 0, pw, ph, pw * 4)
            cr = _cr_new(surf)
            _cr_scale(cr, pw / w, ph / h)
            _render(page, cr)
            _cr_destroy(cr)
            _surf_finish(surf)
            _surf_destroy(surf)
        self._with_page(i, draw)
        return cairo.ImageSurface.create_for_data(buf, cairo.FORMAT_RGB24, pw, ph, pw * 4)

    def text(self, i):
        return self._with_page(i, lambda p: _string(_get_text(p)), "")

    def find(self, i, query):
        """Match rectangles in top-left page coordinates."""
        h = self.page_size(i)[1]

        def find(page):
            lst, out = _find_text(page, query.encode()), []
            for ptr in _walk(lst):
                r = C.cast(ptr, POINTER(_Rect)).contents
                out.append((r.x1, h - r.y2, r.x2, h - r.y1))
                _rect_free(ptr)
            _list_free(lst)
            return out
        return self._with_page(i, find, [])

    def selection(self, i, x1, y1, x2, y2):
        """(text, [rects]) for a drag between two points."""
        def select(page):
            rect, rects = _Rect(x1, y1, x2, y2), []
            lst = _sel_region(page, 1.0, 0, byref(rect))
            for ptr in _walk(lst):
                r = C.cast(ptr, POINTER(_Rect)).contents
                rects.append((r.x1, r.y1, r.x2, r.y2))
                _rect_free(ptr)
            _list_free(lst)
            return _string(_sel_text(page, 0, byref(rect))), rects
        return self._with_page(i, select, ("", []))

    def _dest_page(self, action):
        if action.type != _GOTO_DEST or not action.dest:
            return None
        dest = action.dest.contents
        if dest.type == _NAMED and dest.named:
            found = _find_dest(self._doc, dest.named)
            if not found:
                return None
            page = found.contents.page
            _dest_free(found)
        else:
            page = dest.page
        return page - 1 if 1 <= page <= self.n_pages else None

    def links(self, i):
        """[(rect, target page | None, uri | None)] in top-left coordinates."""
        h = self.page_size(i)[1]

        def collect(page):
            lst, out = _links(page), []
            for ptr in _walk(lst):
                link = C.cast(ptr, POINTER(_Link)).contents
                if not link.action:
                    continue
                act, a = link.action.contents, link.area
                uri = C.cast(act.dest, c_char_p).value.decode("utf-8", "replace") \
                    if act.type == _GOTO_URI and act.dest else None
                target = self._dest_page(act)
                if uri or target is not None:
                    out.append(((a.x1, h - a.y2, a.x2, h - a.y1), target, uri))
            _links_free(lst)
            return out
        return self._with_page(i, collect, [])

    def toc(self):
        out = []

        def walk(it, level):
            while it:
                act = _iter_action(it)
                if act:
                    page = self._dest_page(act.contents)
                    label = (act.contents.title or b"").decode("utf-8", "replace").strip()
                    out.append((level, label or "…", None if page is None else str(page)))
                    _action_free(act)
                child = _iter_child(it)
                if child and level < 12:
                    walk(child, level + 1)
                if not _iter_next(it):
                    break
            if it:
                _iter_free(it)
        walk(_iter_new(self._doc), 0)
        return out
