"""Library navigation: views, formats and the user's categories."""
import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Pango  # noqa: E402

from .icons import image  # noqa: E402

WIDTH = 224


class Sidebar(Gtk.Box):
    """callbacks: on_view(key), on_new(), on_category_menu(id, event), on_settings(), on_help(button)"""

    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.get_style_context().add_class("al-sidebar")
        self.set_size_request(WIDTH, -1)
        self.on_view = self.on_new = self.on_category_menu = self.on_settings = self.on_help = lambda *a: None
        self.view, self._expanded, self._signature, self._counts = "all", False, None, {}
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.list.connect("row-activated", self._activated)
        self.list.connect("button-press-event", self._press)
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroll.add(self.list)
        self.pack_start(scroll, True, True, 0)
        foot = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_bottom=10)
        for icon, label, fn in (("gear", "Cài đặt", lambda b: self.on_settings()),
                                ("help", "Trợ giúp", lambda b: self.on_help(b))):
            b = Gtk.Button(relief=Gtk.ReliefStyle.NONE, can_focus=False)
            b.get_style_context().add_class("al-foot")
            b.add(self._line(icon, label)[0])
            b.connect("clicked", fn)
            foot.pack_start(b, False, False, 0)
        self.pack_start(foot, False, False, 0)

    @staticmethod
    def _line(icon, label, indent=0):
        box = Gtk.Box(spacing=12, margin_start=indent)
        if icon:
            box.pack_start(image(icon), False, False, 0)
        text = Gtk.Label(label=label, xalign=0, ellipsize=Pango.EllipsizeMode.END, max_width_chars=1)
        box.pack_start(text, True, True, 0)
        count = Gtk.Label(xalign=1)
        count.get_style_context().add_class("al-count")
        box.pack_start(count, False, False, 0)
        return box, count

    def _row(self, key, icon, label, indent=0):
        row = Gtk.ListBoxRow(selectable=not key.startswith("!"))
        row.key = key
        box, self._counts[key] = self._line(icon, label, indent)
        if key == "!formats":
            box.pack_end(image("up" if self._expanded else "down", 16), False, False, 0)
        row.add(box)
        self.list.add(row)

    def _separator(self):
        row = Gtk.ListBoxRow(selectable=False, activatable=False, can_focus=False)
        row.key = ""
        row.get_style_context().add_class("al-sep")
        row.add(Gtk.Separator())
        self.list.add(row)

    def update(self, counts, categories):
        """counts: {view key: number}; categories: [(id, name)]"""
        formats = sorted(k for k in counts if k.startswith("fmt:"))
        signature = (tuple(formats), tuple(categories), self._expanded, "kindle" in counts)
        if signature != self._signature:
            self._signature, self._counts = signature, {}
            for c in self.list.get_children():
                self.list.remove(c)
            self._row("all", "books", "Tất cả sách")
            self._row("recent", "recent", "Đọc gần đây")
            self._row("favorite", "star", "Yêu thích")
            if "kindle" in counts:
                self._row("kindle", "kindle", "Trong Kindle")
            self._row("!formats", "file", "Định dạng")
            if self._expanded:
                for k in formats:
                    self._row(k, None, k[4:], 32)
            self._separator()
            self._row("deleted", "trash", "Đã xoá")
            self._separator()
            for i, name in categories:
                self._row(f"cat:{i}", "folder", name)
            self._row("!new", "plus", "Thêm danh mục")
            self.list.show_all()
        self._last = counts, categories
        for key, label in self._counts.items():
            label.set_text(str(counts.get(key) or ""))
        for row in self.list.get_children():
            if row.key == self.view:
                self.list.select_row(row)
                break
        else:
            self.list.unselect_all()

    def _activated(self, box, row):
        if row.key == "!formats":
            self._expanded = not self._expanded
            self.update(*self._last)
        elif row.key == "!new":
            self.on_new()
        elif row.key:
            self.view = row.key
            self.on_view(row.key)

    def _press(self, box, ev):
        row = box.get_row_at_y(int(ev.y))
        if ev.button != 3 or not row or not row.key.startswith("cat:"):
            return False
        self.on_category_menu(int(row.key[4:]), ev)
        return True
