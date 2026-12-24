"""Continuous-scroll PDF reader. Pages render in a worker thread with its own document."""
import bisect
import threading
import unicodedata
from collections import OrderedDict

import cairo
import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from .formats.pdf import PdfDocument  # noqa: E402

GAP = 12
CACHE_BYTES = 384 * 1024 * 1024
MAX_PIXELS = 30_000_000
THEME_BG = {"light": (0.88, 0.88, 0.89), "sepia": (0.88, 0.84, 0.76), "dark": (0.12, 0.13, 0.14), "black": (0, 0, 0)}
MAX_RESULTS = 500


class Renderer:
    """Renders wanted pages, most important first; measures page sizes when idle."""

    def __init__(self, doc, on_page, on_sizes):
        self._path, self._password, self._n = doc.path, doc.password, doc.n_pages
        self._on_page, self._on_sizes = on_page, on_sizes
        self._cond, self._wanted, self._stop = threading.Condition(), [], False
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def want(self, jobs):
        with self._cond:
            self._wanted = list(jobs)
            self._cond.notify()

    def stop(self):
        with self._cond:
            self._stop = True
            self._cond.notify()

    def _run(self):
        doc, measured, batch = PdfDocument(self._path, self._password), 0, []
        while True:
            with self._cond:
                while not self._stop and not self._wanted and measured >= self._n:
                    self._cond.wait()
                if self._stop:
                    return
                job = self._wanted.pop(0) if self._wanted else None
            if job:
                page, scale = job
                try:
                    surface = doc.render(page, scale)
                except (MemoryError, cairo.Error):
                    continue
                GLib.idle_add(self._on_page, self, page, scale, surface)
            else:
                batch.append(doc.page_size(measured))
                measured += 1
                if len(batch) >= 100 or measured == self._n:
                    GLib.idle_add(self._on_sizes, self, measured - len(batch), batch)
                    batch = []


class PdfReader(Gtk.Grid):
    kind = "pdf"

    def __init__(self, settings):
        super().__init__()
        self.settings, self.doc, self._renderer = settings, None, None
        self.on_position = self.on_error = self.on_zoom = lambda *a: None
        self._cache, self._cache_bytes = OrderedDict(), 0
        self._sizes, self._tops, self._links = [], [0], {}
        self._zoom, self._base = 1.0, (595.0, 842.0)
        self._sel = self._hit = self._pending = None
        self._sel_text, self._drag = "", None
        self._search_id = 0
        self._history = []

        self.area = Gtk.DrawingArea(hexpand=True, vexpand=True, can_focus=True)
        self.area.add_events(Gdk.EventMask.SCROLL_MASK | Gdk.EventMask.SMOOTH_SCROLL_MASK |
                             Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK |
                             Gdk.EventMask.POINTER_MOTION_MASK)
        self.vadj, self.hadj = Gtk.Adjustment(), Gtk.Adjustment()
        self.hbar = Gtk.Scrollbar(orientation=Gtk.Orientation.HORIZONTAL, adjustment=self.hadj, no_show_all=True)
        self.attach(self.area, 0, 0, 1, 1)
        self.attach(Gtk.Scrollbar(orientation=Gtk.Orientation.VERTICAL, adjustment=self.vadj), 1, 0, 1, 1)
        self.attach(self.hbar, 0, 1, 1, 1)
        for adj in (self.vadj, self.hadj):
            adj.connect("value-changed", self._scrolled)
        self.area.connect("draw", self._draw)
        self.area.connect("size-allocate", self._resized)
        self.area.connect("scroll-event", self._wheel)
        self.area.connect("button-press-event", self._press)
        self.area.connect("button-release-event", self._release)
        self.area.connect("motion-notify-event", self._motion)

    # -- lifecycle ---------------------------------------------------------
    def open(self, doc, location=""):
        self.close()
        self.doc = doc
        self._base = doc.page_size(0)
        self._sizes = [self._base] * doc.n_pages      # refined in the background
        self._toc = None
        self._zoom = 1.0
        self._renderer = Renderer(doc, self._page_ready, self._sizes_ready)
        page, _, off = location.partition(":")
        try:
            self._pending = (min(int(page), doc.n_pages - 1), float(off or 0))
        except ValueError:
            self._pending = (0, 0.0)
        self._layout()

    def close(self):
        self._search_id += 1
        if self._renderer:
            self._renderer.stop()
        self._renderer = self.doc = None
        self._cache.clear()
        self._links.clear()
        self._history.clear()
        self._cache_bytes, self._sel, self._hit, self._sel_text = 0, None, None, ""

    # -- layout ------------------------------------------------------------
    @property
    def scale(self):
        """Pixels per point; zoom 1.0 fits the first page to the window (max 1000 px wide)."""
        avail = max(100, self.area.get_allocated_width() - 2 * GAP)
        return min(avail, 1000) / self._base[0] * self._zoom

    def _layout(self):
        if not self.doc:
            return
        width, height = self.area.get_allocated_width(), self.area.get_allocated_height()
        if width < 20:
            return                       # not mapped yet; size-allocate calls back
        keep, self._pending = self._pending or self._where(), None
        s, y, tops = self.scale, GAP, []
        for _, h in self._sizes:
            tops.append(y)
            y += round(h * s) + GAP
        self._tops, self._laid_scale = tops, s
        full = max(w for w, _ in self._sizes) * s + 2 * GAP
        self.hadj.configure(min(self.hadj.get_value(), max(0, full - width)) if self.hadj.get_upper() == full
                            else max(0, (full - width) / 2), 0, max(full, width), 40, width * 0.9, width)
        self.hbar.set_visible(full > width + 1)
        page, off = keep
        self.vadj.configure(tops[page] + off * self._sizes[page][1] * s - (0 if off else GAP), 0, max(y, height), 60,
                            height * 0.9, height)
        self._scrolled()

    def _where(self):
        """(page, fraction) at the top of the viewport."""
        y = self.vadj.get_value()
        page = min(len(self._sizes) - 1, max(0, bisect.bisect_right(self._tops, y + GAP) - 1))
        s = getattr(self, "_laid_scale", 1.0)
        return page, min(1.0, max(0.0, (y - self._tops[page]) / (self._sizes[page][1] * s)))

    def _resized(self, area, alloc):
        size = (alloc.width, alloc.height)
        if size != getattr(self, "_alloc", None):
            self._alloc = size
            GLib.idle_add(self._layout)

    def _sizes_ready(self, renderer, start, batch):
        if renderer is self._renderer and self._sizes[start:start + len(batch)] != batch:
            keep = self._pending or self._where()
            self._sizes[start:start + len(batch)] = batch
            self._pending = keep
            self._layout()

    def _visible(self):
        top = self.vadj.get_value()
        bottom = top + self.area.get_allocated_height()
        first = max(0, bisect.bisect_right(self._tops, top) - 1)
        last = max(first, bisect.bisect_left(self._tops, bottom) - 1)
        return range(first, min(last, len(self._sizes) - 1) + 1)

    def _render_scale(self, page):
        w, h = self._sizes[page]
        return round(min(self.scale * self.area.get_scale_factor(), (MAX_PIXELS / (w * h)) ** 0.5), 4)

    def _scrolled(self, *a):
        if not self.doc or not self._tops:
            return
        vis = self._visible()
        near = [p for d in (1, 2) for p in (vis[-1] + d, vis[0] - d) if 0 <= p < len(self._sizes)]
        jobs = [(p, self._render_scale(p)) for p in list(vis) + near]
        self._renderer.want([j for j in jobs if self._cache.get(j[0], (None,))[0] != j[1]])
        self.area.queue_draw()
        self.on_position()

    def _page_ready(self, renderer, page, scale, surface):
        if renderer is not self._renderer:
            return
        old = self._cache.pop(page, None)
        if old:
            self._cache_bytes -= old[1].get_stride() * old[1].get_height()
        self._cache[page] = (scale, surface)
        self._cache_bytes += surface.get_stride() * surface.get_height()
        visible = self._visible()
        for p in list(self._cache):
            if self._cache_bytes <= CACHE_BYTES:
                break
            if p not in visible and p != page:
                s = self._cache.pop(p)[1]
                self._cache_bytes -= s.get_stride() * s.get_height()
        if page in visible:
            self.area.queue_draw()

    # -- drawing -----------------------------------------------------------
    def _page_x(self, page):
        w = self._sizes[page][0] * self.scale
        return round((self.hadj.get_upper() - w) / 2 - self.hadj.get_value())

    def _draw(self, area, cr):
        theme = self.settings["theme"]
        cr.set_source_rgb(*THEME_BG[theme])
        cr.paint()
        if not self.doc or not self._tops:
            return
        s, top, dark = self.scale, self.vadj.get_value(), theme in ("dark", "black")
        for p in self._visible():
            w, h = (round(v * s) for v in self._sizes[p])
            cr.save()
            cr.translate(self._page_x(p), round(self._tops[p] - top))
            cr.rectangle(0, 0, w, h)
            cr.clip()
            cr.set_source_rgb(1, 1, 1)
            cr.paint()
            cached = self._cache.get(p)
            if cached:
                self._cache.move_to_end(p)
                surf = cached[1]
                cr.save()
                cr.scale(w / surf.get_width(), h / surf.get_height())
                cr.set_source_surface(surf, 0, 0)
                if surf.get_width() == w:
                    cr.get_source().set_filter(cairo.FILTER_NEAREST)
                cr.paint()
                cr.restore()
            for rects, color in ((self._sel, (0.2, 0.5, 1.0)), (self._hit, (1.0, 0.75, 0.1))):
                if rects and rects[0] == p:
                    cr.set_operator(cairo.OPERATOR_MULTIPLY)
                    cr.set_source_rgba(*color, 0.45)
                    for x1, y1, x2, y2 in rects[1]:
                        cr.rectangle(x1 * s, y1 * s, (x2 - x1) * s, (y2 - y1) * s)
                    cr.fill()
            if dark:
                cr.set_operator(cairo.OPERATOR_DIFFERENCE)
                cr.set_source_rgb(0.92, 0.92, 0.92)
                cr.paint()
            elif theme == "sepia":
                cr.set_operator(cairo.OPERATOR_MULTIPLY)
                cr.set_source_rgb(0.97, 0.94, 0.87)
                cr.paint()
            cr.restore()

    # -- input -------------------------------------------------------------
    def _wheel(self, area, ev):
        ok, dx, dy = ev.get_scroll_deltas()
        if not ok:
            dy = {Gdk.ScrollDirection.UP: -1, Gdk.ScrollDirection.DOWN: 1}.get(ev.direction, 0)
            dx = {Gdk.ScrollDirection.LEFT: -1, Gdk.ScrollDirection.RIGHT: 1}.get(ev.direction, 0)
        if ev.state & Gdk.ModifierType.CONTROL_MASK:
            if dy:
                self.zoom(1 if dy < 0 else -1)
        elif ev.state & Gdk.ModifierType.SHIFT_MASK:
            self.hadj.set_value(self.hadj.get_value() + (dx or dy) * 80)
        else:
            self.vadj.set_value(self.vadj.get_value() + dy * 110)
            self.hadj.set_value(self.hadj.get_value() + dx * 80)
        return True

    def _locate(self, x, y, page=None):
        """Widget coordinates to (page, x, y) in points."""
        y += self.vadj.get_value()
        if page is None:
            page = max(0, bisect.bisect_right(self._tops, y) - 1)
        return page, (x - self._page_x(page)) / self.scale, (y - self._tops[page]) / self.scale

    def _link_at(self, x, y):
        page, px, py = self._locate(x, y)
        if page not in self._links:
            self._links[page] = self.doc.links(page)
        return next((lk for lk in self._links[page] if lk[0][0] <= px <= lk[0][2] and lk[0][1] <= py <= lk[0][3]), None)

    def _press(self, area, ev):
        area.grab_focus()
        if ev.button == 1 and self.doc:
            self._drag = self._locate(ev.x, ev.y) + (ev.x, ev.y)
            self._sel, self._sel_text = None, ""
            area.queue_draw()
        elif ev.button == 3 and self._sel_text:
            menu, item = Gtk.Menu(attach_widget=area), Gtk.MenuItem(label="Sao chép")
            item.connect("activate", lambda *_: self.copy())
            menu.append(item)
            menu.show_all()
            menu.popup_at_pointer(ev)
        return True

    def _motion(self, area, ev):
        if not self.doc:
            return
        if self._drag and ev.state & Gdk.ModifierType.BUTTON1_MASK:
            page, x0, y0, wx, wy = self._drag
            if abs(ev.x - wx) + abs(ev.y - wy) > 4:
                _, x, y = self._locate(ev.x, ev.y, page)
                self._sel_text, rects = self.doc.selection(page, x0, y0, x, y)
                self._sel = (page, rects)
                area.queue_draw()
            return
        name = "pointer" if self._link_at(ev.x, ev.y) else None
        if name != getattr(self, "_cursor", None):
            self._cursor = name
            area.get_window().set_cursor(Gdk.Cursor.new_from_name(area.get_display(), name) if name else None)

    def _release(self, area, ev):
        drag, self._drag = self._drag, None
        if ev.button == 1 and drag and not self._sel and self.doc:
            link = self._link_at(ev.x, ev.y)
            if link and link[1] is not None:
                self._history.append(self.location())
                self.goto(str(link[1]))
            elif link and link[2].startswith(("http://", "https://", "mailto:")):
                Gtk.show_uri_on_window(self.get_toplevel(), link[2], Gdk.CURRENT_TIME)
        return True

    def copy(self):
        if self._sel_text:
            Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(self._sel_text, -1)

    # -- navigation --------------------------------------------------------
    def goto(self, target):
        """'page', 'page:fraction' or 'page@x1,y1,x2,y2' (search hit)."""
        if not self.doc or not target:
            return
        self._hit = None
        if "@" in target:
            page, _, rect = target.partition("@")
            page, rect = int(page), tuple(float(v) for v in rect.split(","))
            self._hit = (page, [rect])
            off = max(0.0, rect[1] / self._sizes[page][1] - 0.15)
        else:
            page, _, off = target.partition(":")
            page, off = int(page), float(off or 0)
        self._pending = (min(max(page, 0), self.doc.n_pages - 1), off)
        self._layout()

    def step_chapter(self, delta, suffix=""):
        self.goto(str(self._where()[0] + delta))

    def turn(self, direction):
        self.vadj.set_value(self.vadj.get_value() + direction * self.vadj.get_page_size() * 0.92)

    def line(self, direction):
        self.vadj.set_value(self.vadj.get_value() + direction * 60)

    def history_back(self):
        if self._history:
            self.goto(self._history.pop())

    def zoom(self, direction):
        self._zoom = 1.0 if not direction else min(6.0, max(0.25, self._zoom * 1.15 ** direction))
        self._layout()

    @property
    def progress(self):
        span = self.vadj.get_upper()
        return min(1.0, (self.vadj.get_value() + self.vadj.get_page_size()) / span) if span else 0.0

    def goto_progress(self, p):
        self.vadj.set_value(p * self.vadj.get_upper() - self.vadj.get_page_size())

    def location(self):
        page, off = self._pending or self._where()
        return f"{page}:{off:.4f}"

    def _current(self):
        """Page covering the middle of the viewport."""
        y = self.vadj.get_value() + self.vadj.get_page_size() / 2
        return max(0, bisect.bisect_right(self._tops, y) - 1)

    def position_label(self):
        i = self.toc_index()
        return self.toc[i][1] if i is not None else "", f"Trang {self._current() + 1}/{self.doc.n_pages}"

    @property
    def toc(self):
        if self._toc is None:
            self._toc = self.doc.toc()
        return self._toc

    def toc_index(self):
        page, best = self._current(), None
        for i, (_, _, target) in enumerate(self.toc):
            if target is not None and int(target) <= page:
                best = i
        return best

    def apply_settings(self):
        self.area.queue_draw()

    def snippet(self, callback):
        callback(f"Trang {self._current() + 1}")

    # -- search ------------------------------------------------------------
    def search(self, query, on_results, on_done):
        self._search_id += 1
        token, path, password = self._search_id, self.doc.path, self.doc.password
        query = unicodedata.normalize("NFC", query)

        def deliver(rows):
            if token == self._search_id:
                on_results(rows)

        def run():
            doc, found = PdfDocument(path, password), 0
            for p in range(doc.n_pages):
                if token != self._search_id:
                    return
                hits = doc.find(p, query)
                if not hits:
                    continue
                text = " ".join(doc.text(p).split())
                low, at, rows = text.lower(), -1, []
                for r in hits:
                    nxt = low.find(query.lower(), at + 1)
                    at = nxt if nxt >= 0 else at
                    ctx = (text[max(0, at - 40):at], text[at:at + len(query)], text[at + len(query):at + len(query) + 60]) \
                        if nxt >= 0 else ("", query, "")
                    rows.append((f"Trang {p + 1}", *ctx, f"{p}@" + ",".join(f"{v:.1f}" for v in r)))
                found += len(rows)
                GLib.idle_add(deliver, rows)
                if found >= MAX_RESULTS:
                    break
            GLib.idle_add(lambda: on_done(found, found >= MAX_RESULTS) if token == self._search_id else None)
        threading.Thread(target=run, daemon=True).start()

    def cancel_search(self):
        self._search_id += 1
