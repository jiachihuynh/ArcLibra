"""Library books as a cover grid or a list."""
import colorsys
import math
import os
import time
import zlib

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GdkPixbuf, GLib, GObject, Gtk, Pango, PangoCairo  # noqa: E402

MIN_W, MAX_W, TEXT = 156, 230, 70     # cover width range, height of the caption
GAP, PAD = 16, 6
MARGIN = 18
BLUE = (0.122, 0.31, 0.878)
COL_ID, COL_TITLE, COL_AUTHOR, COL_FORMAT, COL_PROGRESS, COL_NAME, COL_STAR, COL_PERCENT, COL_OPENED, COL_KINDLE = range(10)


def _rounded(cr, x, y, w, h, r):
    cr.new_sub_path()
    for cx, cy, a in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0), (x + r, y + h - r, 90), (x + r, y + r, 180)):
        cr.arc(cx, cy, r, a * 0.0174533, (a + 90) * 0.0174533)
    cr.close_path()


class BookCell(Gtk.CellRenderer):
    book_id = GObject.Property(type=int)
    title = GObject.Property(type=str)
    author = GObject.Property(type=str)
    star = GObject.Property(type=bool, default=False)
    progress = GObject.Property(type=float)
    kindle = GObject.Property(type=bool, default=False)

    def __init__(self, cover_path):
        super().__init__()
        self._cover_path, self._surfaces = cover_path, {}
        self.resize(MIN_W)

    def resize(self, width):
        self.w, self.h = width, round(width * 1.5)
        self._surfaces.clear()

    def do_get_preferred_width(self, widget):
        return self.w, self.w

    def do_get_preferred_height(self, widget):
        return self.h + TEXT, self.h + TEXT

    def do_get_preferred_height_for_width(self, widget, width):
        return self.h + TEXT, self.h + TEXT

    def forget(self, book_id):
        self._surfaces.pop(book_id, None)

    def _surface(self, factor):
        """Cover scaled to the cell, decoded only when first drawn."""
        key = self.book_id
        if key not in self._surfaces:
            surface = None
            path = self._cover_path(key)
            if os.path.exists(path):
                try:
                    pb = GdkPixbuf.Pixbuf.new_from_file(path)
                    pw, ph = self.w * factor, self.h * factor
                    k = max(pw / pb.get_width(), ph / pb.get_height())
                    if pb.get_width() / pb.get_height() > 1.1 or pb.get_width() / pb.get_height() < 0.5:
                        k = min(pw / pb.get_width(), ph / pb.get_height())       # odd shapes: show it all
                    pb = pb.scale_simple(max(1, round(pb.get_width() * k)), max(1, round(pb.get_height() * k)),
                                         GdkPixbuf.InterpType.BILINEAR)
                    surface = Gdk.cairo_surface_create_from_pixbuf(pb, factor, None)
                except GLib.Error:
                    pass
            if len(self._surfaces) > 600:
                self._surfaces.clear()
            self._surfaces[key] = surface
        return self._surfaces[key]

    def _layout(self, widget, text, width, size, bold=False, lines=1):
        layout = widget.create_pango_layout(text)
        desc = widget.get_pango_context().get_font_description().copy()
        desc.set_absolute_size(size * Pango.SCALE)
        if bold:
            desc.set_weight(Pango.Weight.SEMIBOLD)
        layout.set_font_description(desc)
        layout.set_width(round(width * Pango.SCALE))
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        layout.set_ellipsize(Pango.EllipsizeMode.END)
        layout.set_height(-lines)
        return layout

    def do_render(self, cr, widget, background, area, flags):
        x, y = area.x + (area.width - self.w) / 2, area.y
        if flags & Gtk.CellRendererState.SELECTED:
            cr.set_source_rgba(*BLUE, 0.22)
            _rounded(cr, x - 5, y - 5, self.w + 10, self.h + 10, 9)
            cr.fill()
        cr.save()
        _rounded(cr, x, y, self.w, self.h, 5)
        cr.clip()
        surface = self._surface(widget.get_scale_factor())
        if surface:
            cr.set_source_rgb(0.5, 0.5, 0.5)
            cr.paint_with_alpha(0.25)
            f = widget.get_scale_factor()
            cr.set_source_surface(surface, round(x + (self.w - surface.get_width() / f) / 2),
                                  round(y + (self.h - surface.get_height() / f) / 2))
            cr.paint()
        else:
            hue = (zlib.crc32((self.author or self.title or "").encode()) % 360) / 360
            cr.set_source_rgb(*colorsys.hls_to_rgb(hue, 0.32, 0.32))
            cr.paint()
            cr.set_source_rgba(1, 1, 1, 0.95)
            layout = self._layout(widget, self.title or "", self.w - 28, 16, True, 6)
            layout.set_alignment(Pango.Alignment.CENTER)
            cr.move_to(x + 14, y + max(16, (self.h - layout.get_pixel_size()[1]) / 2 - 8))
            PangoCairo.show_layout(cr, layout)
        if self.progress > 0:
            bx, by, bw, bh = x + 5, y + self.h - 22, self.w - 10, 16
            _rounded(cr, bx, by, bw, bh, 3)
            cr.clip()
            cr.set_source_rgba(0.13, 0.16, 0.3, 0.72)
            cr.paint()
            cr.set_source_rgb(*BLUE)
            cr.rectangle(bx, by, max(3, bw * self.progress), bh)
            cr.fill()
            label = self._layout(widget, f"{self.progress * 100:.0f}%" if self.progress >= 0.01 else "<1%", bw, 11, True)
            label.set_alignment(Pango.Alignment.CENTER)
            cr.set_source_rgb(1, 1, 1)
            cr.move_to(bx, by + (bh - label.get_pixel_size()[1]) / 2)
            PangoCairo.show_layout(cr, label)
        cr.restore()
        _rounded(cr, x + 0.5, y + 0.5, self.w - 1, self.h - 1, 5)
        cr.set_source_rgba(0.5, 0.5, 0.5, 0.35)
        cr.set_line_width(1)
        cr.stroke()

        if self.star:
            for i in range(10):
                r, t = (12 if i % 2 == 0 else 5.2), math.pi * (i / 5 - 0.5)
                cr.line_to(x + 19 + r * math.cos(t), y + 20 + r * math.sin(t))
            cr.close_path()
            cr.set_line_join(cairo.LINE_JOIN_ROUND)
            cr.set_source_rgba(0, 0, 0, 0.45)
            cr.set_line_width(3)
            cr.stroke_preserve()
            cr.set_source_rgb(1, 0.79, 0.16)
            cr.fill()

        if self.kindle:                  # tick: this book is on the connected Kindle
            cx, cy = x + self.w - 19, y + 19
            cr.arc(cx, cy, 13, 0, 2 * math.pi)
            cr.set_source_rgb(1, 1, 1)
            cr.fill()
            cr.arc(cx, cy, 11, 0, 2 * math.pi)
            cr.set_source_rgb(0.09, 0.6, 0.29)
            cr.fill()
            cr.move_to(cx - 5, cy + 0.5)
            cr.line_to(cx - 1.5, cy + 4)
            cr.line_to(cx + 5, cy - 3.5)
            cr.set_source_rgb(1, 1, 1)
            cr.set_line_width(2.4)
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            cr.set_line_join(cairo.LINE_JOIN_ROUND)
            cr.stroke()

        title = self._layout(widget, self.title or "", self.w, 14, True, 2)
        cr.set_source_rgb(0.1, 0.11, 0.13)
        cr.move_to(x, y + self.h + 9)
        PangoCairo.show_layout(cr, title)
        if self.author:
            cr.set_source_rgb(0.42, 0.43, 0.47)
            cr.move_to(x, y + self.h + 12 + title.get_pixel_size()[1])
            PangoCairo.show_layout(cr, self._layout(widget, self.author, self.w, 12))


class Shelf(Gtk.Stack):
    """callbacks: on_open(book_id), on_menu(book_id | None, event), on_sort(key)"""

    def __init__(self, library):
        super().__init__()
        self.library = library
        self._width, self._resize_timer = MIN_W, 0
        self.on_open = self.on_menu = self.on_sort = lambda *a: None
        self.store = Gtk.ListStore(int, str, str, str, float, str, bool, int, str, bool)
        self.grid = Gtk.IconView(item_width=MIN_W, column_spacing=GAP, row_spacing=14, margin=MARGIN, item_padding=PAD,
                                 selection_mode=Gtk.SelectionMode.SINGLE, activate_on_single_click=True)
        self.cell = BookCell(library.cover_path)
        self.grid.pack_start(self.cell, False)
        for name, col in (("book_id", COL_ID), ("title", COL_TITLE), ("author", COL_AUTHOR), ("star", COL_STAR),
                          ("progress", COL_PROGRESS), ("kindle", COL_KINDLE)):
            self.grid.add_attribute(self.cell, name, col)
        self.grid.set_tooltip_column(COL_NAME)

        self.list = Gtk.TreeView(activate_on_single_click=True, enable_search=False)
        for label, col, width, sort in (("Tên sách", COL_TITLE, 0, "title"), ("Tác giả", COL_AUTHOR, 200, "author"),
                                        ("Định dạng", COL_FORMAT, 100, None), ("Tiến độ", COL_PERCENT, 130, None),
                                        ("Đọc lần cuối", COL_OPENED, 130, "recent")):
            column = Gtk.TreeViewColumn(label)
            column.set_properties(sizing=Gtk.TreeViewColumnSizing.FIXED, expand=not width, resizable=True,
                                  fixed_width=width or 220)
            if col == COL_PERCENT:
                cell = Gtk.CellRendererProgress(ypad=8, xpad=8)
                column.pack_start(cell, True)
                column.add_attribute(cell, "value", col)
            else:
                cell = Gtk.CellRendererText(ypad=9, xpad=8, ellipsize=Pango.EllipsizeMode.END)
                column.pack_start(cell, True)
                column.add_attribute(cell, "text", col)
            if col == COL_TITLE:
                star = Gtk.CellRendererText(text="★", foreground="#e8a800")
                column.pack_start(star, False)
                column.add_attribute(star, "visible", COL_STAR)
                tick = Gtk.CellRendererText(text="✓ Kindle", foreground="#17994a", xpad=8)
                column.pack_start(tick, False)
                column.add_attribute(tick, "visible", COL_KINDLE)
            if sort:
                column.set_clickable(True)
                column.connect("clicked", lambda _, k=sort: self.on_sort(k))
            self.list.append_column(column)

        for name, view in (("grid", self.grid), ("list", self.list)):
            view.connect("button-press-event", self._press)
            scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.AUTOMATIC if name == "list"
                                        else Gtk.PolicyType.NEVER)
            scroll.get_style_context().add_class("library-view")
            scroll.add(view)
            scroll.show_all()
            self.add_named(scroll, name)
        self.grid.connect("item-activated", lambda v, path: self.on_open(self.store[path][COL_ID]))
        self.list.connect("row-activated", lambda v, path, c: self.on_open(self.store[path][COL_ID]))
        self.get_child_by_name("grid").connect("size-allocate", self._spread)
        self.set_layout(library.settings["layout"])

    @property
    def view(self):
        return self.list if self.get_visible_child_name() == "list" else self.grid

    def set_layout(self, name):
        self.set_visible_child_name(name)
        self.list.set_model(None)
        self.grid.set_model(None)
        self.view.set_model(self.store)

    def _spread(self, scroll, area):
        """Grow the covers so that a full row fills the width."""
        room = area.width - 2 * MARGIN
        columns = max(1, (room + GAP) // (MIN_W + 2 * PAD + GAP))
        width = min(MAX_W, (room - (columns - 1) * GAP) // columns - 2 * PAD)
        if width != self._width:
            self._width = width
            if not self._resize_timer:
                self._resize_timer = GLib.timeout_add(40, self._resize)

    def _resize(self):
        self._resize_timer = 0
        self.cell.resize(self._width)
        self.grid.set_item_width(self._width)
        if self.view is self.grid:
            self._set_model(self.grid, self.grid.get_vadjustment().get_value())
        return False

    def _set_model(self, view, at):
        """(Re)attach the store and scroll to `at` once it is laid out."""
        adj = view.get_vadjustment()
        view.set_model(None)
        view.set_model(self.store)

        def back():
            adj.set_value(at)
            return False
        GLib.idle_add(back, priority=GLib.PRIORITY_LOW)

    def _press(self, view, ev):
        if ev.button != 3:
            return False
        path = view.get_path_at_pos(int(ev.x), int(ev.y))
        if path and view is self.list:
            path = path[0]
            view.get_selection().select_path(path)
        elif path:
            view.select_path(path)
        self.on_menu(self.store[path][COL_ID] if path else None, ev)
        return True

    def fill(self, rows, keep=False, on_kindle=()):
        """on_kindle: ids of the books to tick"""
        view = self.view
        at = view.get_vadjustment().get_value()
        view.set_model(None)
        self.store.clear()
        for r in rows:
            tip = GLib.markup_escape_text("\n".join(filter(None, (r["title"], r["author"], r["format"],
                                                                 r["id"] in on_kindle and "Đã có trong Kindle"))))
            opened = time.strftime("%d/%m/%Y", time.localtime(r["opened"])) if r["opened"] else ""
            self.store.append([r["id"], r["title"], r["author"], r["format"], r["progress"], tip, bool(r["favorite"]),
                               round(r["progress"] * 100), opened, r["id"] in on_kindle])
        self._set_model(view, at if keep else 0)
