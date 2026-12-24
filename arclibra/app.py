"""Application window: library, reader chrome, shortcuts."""
import os
import sys
import threading
import time

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from . import APP_ID, __version__  # noqa: E402
from .formats import EXTENSIONS, BookError, PasswordRequired, display_name, open_reflowable, sniff  # noqa: E402
from .icons import THEMED, image  # noqa: E402
from .library import DEFAULT_FOLDER, Library  # noqa: E402
from .sidebar import WIDTH, Sidebar  # noqa: E402

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
WIN = os.name == "nt"
WEB_KEYS = {"ArrowLeft": "Left", "ArrowRight": "Right", "ArrowUp": "Up", "ArrowDown": "Down", "PageUp": "Page_Up",
            "PageDown": "Page_Down", " ": "space", "Backspace": "BackSpace", "+": "plus", "-": "minus", "=": "equal"}
BENCH = os.environ.get("ARCLIBRA_BENCH")
_T0 = time.monotonic()
SORTS = (("recent", "Đọc gần đây"), ("added", "Mới thêm"), ("title", "Tên sách"), ("author", "Tác giả"))
SHORTCUTS = (("← →, PageUp/PageDown, Space", "Lật trang"), ("Ctrl + ← →", "Chương (hoặc trang PDF) trước, sau"),
             ("Ctrl + F", "Tìm trong sách"), ("Ctrl + T", "Mục lục"), ("Ctrl + D", "Đánh dấu trang"),
             ("Ctrl + +  /  −  /  0", "Cỡ chữ, thu phóng"), ("Alt + ←", "Quay lại sau khi bấm liên kết"),
             ("F11", "Toàn màn hình"), ("Esc", "Đóng khung bên, về thư viện"), ("Ctrl + O", "Mở file"))
EMPTY = {"recent": "Chưa đọc cuốn nào gần đây", "deleted": "Không có sách nào đã xoá",
         "favorite": "Chưa có sách yêu thích.\nBấm chuột phải vào sách rồi chọn Thêm vào yêu thích.",
         "kindle": "Kindle chưa có cuốn nào trong thư viện này.",
         "cat": "Danh mục này chưa có sách.\nBấm chuột phải vào sách rồi chọn Danh mục."}


def bench(label):
    if BENCH:
        print(f"[bench] {label}: {(time.monotonic() - _T0) * 1000:.0f} ms", file=sys.stderr, flush=True)


def icon_button(icon, tip, cls=Gtk.Button, **kw):
    b = cls(tooltip_text=tip, **kw)
    b.add(image(THEMED[icon], 18) if WIN else Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON))
    b.set_can_focus(False)
    return b


class Window(Gtk.ApplicationWindow):
    def __init__(self, app, library):
        super().__init__(application=app, title="ArcLibra", icon_name=None if WIN else "arclibra")
        self.lib, self.app = library, app
        self.reader = self._web = self._pdf = self.book_id = None
        self._worker = None
        self._save_timer = self._refresh_timer = self._toast_timer = self._search_timer = 0
        self._scanning = self._quiet = self._fullscreen = False
        self.set_default_size(*library.settings["window"])
        if library.settings["maximized"]:
            self.maximize()
        self._build()
        self.connect("key-press-event", self._on_key)
        self.connect("delete-event", self._on_close)
        self.connect("window-state-event", self._on_state)
        self.drag_dest_set(Gtk.DestDefaults.ALL, [], Gdk.DragAction.COPY)
        self.drag_dest_add_uri_targets()
        self.connect("drag-data-received", self._on_drop)

    # ---------------------------------------------------------------- build
    def _build(self):
        self.headers = Gtk.Stack(transition_type=Gtk.StackTransitionType.NONE, vhomogeneous=False)
        self.headers.add_named(self._library_header(), "library")
        self.headers.add_named(self._reader_header(), "reader")
        if not WIN:                      # Windows keeps its own title bar, snapping included
            self.set_titlebar(self.headers)

        self.pages = Gtk.Stack(transition_type=Gtk.StackTransitionType.NONE)
        self.pages.add_named(self._library_page(), "library")
        self.pages.add_named(self._reader_page(), "reader")
        overlay = Gtk.Overlay()
        overlay.add(self.pages)
        self.toast_label = Gtk.Label(wrap=True, max_width_chars=70)
        self.toast_label.get_style_context().add_class("toast")
        if WIN:                          # the web view is a native window that covers GTK overlays
            self.toast = Gtk.Window(type=Gtk.WindowType.POPUP, transient_for=self)
            self.toast.add(self.toast_label)
            self.toast_label.get_style_context().add_class("toast-window")
            self.toast_label.show()
            page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            page.pack_start(self.headers, False, False, 0)
            page.pack_start(overlay, True, True, 0)
            self.add(page)
            page.show()
        else:
            self.toast = self.toast_label
            self.toast_label.set_properties(halign=Gtk.Align.CENTER, valign=Gtk.Align.END, no_show_all=True)
            overlay.add_overlay(self.toast_label)
            overlay.set_overlay_pass_through(self.toast_label, True)
            self.add(overlay)
        overlay.show_all()
        self.headers.show_all()

    def _library_header(self):
        """Brand beside the window buttons and the toolbar, all in the title bar."""
        brand = Gtk.Box(spacing=11, valign=Gtk.Align.START, margin_top=14, margin_start=14)
        logo = Gtk.Image.new_from_gicon(Gio.FileIcon.new(Gio.File.new_for_path(os.path.join(DATA, "arclibra.svg"))),
                                        Gtk.IconSize.DIALOG)
        logo.set_pixel_size(42)
        brand.pack_start(logo, False, False, 0)
        names = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
        for text, cls in (("ArcLibra", "al-brand"), ("Ebook Reader", "al-brand-sub")):
            label = Gtk.Label(label=text, xalign=0)
            label.get_style_context().add_class(cls)
            names.pack_start(label, False, False, 0)
        brand.pack_start(names, False, False, 0)
        left = Gtk.EventBox()
        left.set_size_request(WIDTH, -1)
        left.get_style_context().add_class("al-sidebar")
        left.add(brand)

        tools = Gtk.Box(spacing=10)
        tools.get_style_context().add_class("al-tools")
        for icon, text, fn in (("plus", "Thêm sách", self.add_files), ("folder-add", "Thêm thư mục", self.choose_folder),
                               ("kindle", "Gửi sang Kindle", lambda: self.kindle.choose(self))):
            b, box = Gtk.Button(can_focus=False), Gtk.Box(spacing=8)
            box.pack_start(image(icon, 20, "#1f4fe0"), False, False, 0)
            box.pack_start(Gtk.Label(label=text), False, False, 0)
            b.add(box)
            b.get_style_context().add_class("al-add")
            b.connect("clicked", lambda _, f=fn: f())
            tools.pack_start(b, False, False, 0)
        self.search = Gtk.SearchEntry(placeholder_text="Tìm kiếm…", width_chars=12)
        self.search.get_style_context().add_class("al-search")
        self.search.connect("search-changed", lambda *_: self.refresh())
        self.search.connect("activate", lambda *_: self._open_first())
        tools.pack_start(self.search, True, True, 6)
        self.spinner = Gtk.Spinner(tooltip_text="Đang đọc thông tin sách")
        tools.pack_start(self.spinner, False, False, 0)
        group = None
        for key, tip in (("grid", "Dạng lưới"), ("list", "Dạng danh sách")):
            b = Gtk.RadioButton(draw_indicator=False, group=group, tooltip_text=tip, can_focus=False)
            group = group or b
            b.add(image(key, 22))
            b.get_style_context().add_class("al-layout")
            b.set_active(self.lib.settings["layout"] == key)
            b.connect("toggled", lambda w, k=key: w.get_active() and self._set_layout(k))
            tools.pack_start(b, False, False, 0)

        bar = Gtk.HeaderBar(show_close_button=True, title="ArcLibra", custom_title=Gtk.Label())
        bar.get_style_context().add_class("al-controls")
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        right.get_style_context().add_class("al-top")
        if not WIN:
            right.pack_start(bar, False, False, 0)
        else:
            tools.set_margin_top(10)
        right.pack_start(tools, False, False, 0)
        header = Gtk.Box()
        header.pack_start(left, False, False, 0)
        header.pack_start(right, True, True, 0)
        return header

    def _library_page(self):
        from .kindlebar import KindleBar
        from .shelf import Shelf
        self.shelf = Shelf(self.lib)
        self.shelf.on_open, self.shelf.on_menu, self.shelf.on_sort = self.open_book, self._book_menu, self._sort
        self.nav = Sidebar()
        self.nav.on_view = lambda key: self.refresh()
        self.nav.on_new, self.nav.on_category_menu = self._new_category, self._category_menu
        self.nav.on_settings, self.nav.on_help = self._show_settings, self._help_menu
        empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, valign=Gtk.Align.CENTER,
                        halign=Gtk.Align.CENTER)
        title = Gtk.Label(label="Chưa có sách nào")
        title.get_style_context().add_class("empty-title")
        button = Gtk.Button(label="Chọn thư mục sách", halign=Gtk.Align.CENTER)
        button.get_style_context().add_class("suggested-action")
        button.connect("clicked", lambda *_: self.choose_folder())
        for w in (title, Gtk.Label(label="Chọn thư mục chứa EPUB, AZW3, MOBI, PDF, hoặc kéo thả file vào đây.\n"
                                         "File gốc luôn nằm nguyên chỗ cũ.", justify=Gtk.Justification.CENTER), button):
            empty.pack_start(w, False, False, 0)
        self.shelf_stack = Gtk.Stack()
        self.shelf_stack.add_named(self.shelf, "grid")
        self.shelf_stack.add_named(empty, "empty")
        self.nothing = Gtk.Label(justify=Gtk.Justification.CENTER)
        self.shelf_stack.add_named(self.nothing, "nothing")
        self.shelf_stack.get_style_context().add_class("al-body")
        self.kindle = KindleBar(self.lib)
        self.kindle.on_change = lambda: self.reader is None and self.refresh()
        self.kindle.on_message = self.notify_user
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        body.pack_start(self.shelf_stack, True, True, 0)
        body.pack_start(self.kindle, False, False, 0)
        page = Gtk.Box()
        page.pack_start(self.nav, False, False, 0)
        page.pack_start(body, True, True, 0)
        return page

    def _reader_header(self):
        self.reader_bar = bar = Gtk.HeaderBar(show_close_button=not WIN)
        back = icon_button("go-previous-symbolic", "Về thư viện")
        back.connect("clicked", lambda *_: self.close_book())
        bar.pack_start(back)
        self.side_btn = icon_button("view-list-symbolic", "Mục lục, dấu trang, tìm kiếm", Gtk.ToggleButton)
        self.side_btn.connect("toggled", self._on_sidebar)
        bar.pack_start(self.side_btn)
        look = icon_button("preferences-desktop-font-symbolic", "Giao diện đọc", Gtk.Button if WIN else Gtk.MenuButton)
        if WIN:
            self.look = Gtk.Window(title="Giao diện đọc", transient_for=self, resizable=False,
                                   type_hint=Gdk.WindowTypeHint.DIALOG, window_position=Gtk.WindowPosition.CENTER_ON_PARENT)
            self.look.add(self._appearance())
            self.look.connect("delete-event", lambda w, e: w.hide_on_delete())
            look.connect("clicked", lambda *_: self.look.present())
        else:
            pop = Gtk.Popover()
            pop.add(self._appearance())
            look.set_popover(pop)
        full = icon_button("view-fullscreen-symbolic", "Toàn màn hình (F11)")
        full.connect("clicked", lambda *_: self.toggle_fullscreen())
        mark = icon_button("bookmark-new-symbolic", "Đánh dấu trang này (Ctrl+D)")
        mark.connect("clicked", lambda *_: self.add_bookmark())
        find = icon_button("edit-find-symbolic", "Tìm trong sách (Ctrl+F)")
        find.connect("clicked", lambda *_: self.show_side("find"))
        for b in (full, look, mark, find):
            bar.pack_end(b)
        return bar

    def _reader_page(self):
        self.reader_stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.NONE)
        self.side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, no_show_all=True)
        self.side_stack = Gtk.Stack()
        switch = Gtk.StackSwitcher(stack=self.side_stack, halign=Gtk.Align.CENTER, margin=8)

        def scrolled(child):
            s = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
            s.add(child)
            return s

        # contents
        self.toc_store = Gtk.TreeStore(str, str, int)
        self.toc_view = Gtk.TreeView(model=self.toc_store, headers_visible=False, enable_search=False,
                                     activate_on_single_click=True)
        self.toc_view.append_column(Gtk.TreeViewColumn("", Gtk.CellRendererText(
            ellipsize=Pango.EllipsizeMode.END, ypad=5), text=0))
        self.toc_view.connect("row-activated", lambda v, p, c: self._jump(self.toc_store[p][1]))
        self.side_stack.add_titled(scrolled(self.toc_view), "toc", "Mục lục")

        # bookmarks
        self.marks = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.marks.connect("row-activated", lambda b, row: self._jump(row.location))
        self.marks.set_placeholder(self._hint("Chưa có dấu trang.\nBấm Ctrl+D để đánh dấu trang đang đọc."))
        self.side_stack.add_titled(scrolled(self.marks), "marks", "Dấu trang")

        # search
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.find_entry = Gtk.SearchEntry(placeholder_text="Tìm trong sách", margin_start=8, margin_end=8)
        self.find_entry.connect("search-changed", lambda *_: self._find())
        self.find_status = Gtk.Label(margin=6)
        self.find_store = Gtk.ListStore(str, str)
        view = Gtk.TreeView(model=self.find_store, headers_visible=False, enable_search=False,
                            activate_on_single_click=True)
        view.append_column(Gtk.TreeViewColumn("", Gtk.CellRendererText(
            wrap_mode=Pango.WrapMode.WORD_CHAR, wrap_width=270, ypad=6), markup=0))
        view.connect("row-activated", lambda v, p, c: self._jump(self.find_store[p][1]))
        box.pack_start(self.find_entry, False, False, 0)
        box.pack_start(self.find_status, False, False, 0)
        box.pack_start(scrolled(view), True, True, 0)
        self.side_stack.add_titled(box, "find", "Tìm")
        self.side.pack_start(switch, False, False, 0)
        self.side.pack_start(self.side_stack, True, True, 0)
        for w in (switch, self.side_stack):
            w.show_all()

        # footer
        self.footer = Gtk.Box(spacing=12)
        self.footer.get_style_context().add_class("reader-footer")
        self.where = Gtk.Label(ellipsize=Pango.EllipsizeMode.END, xalign=0, width_chars=22, max_width_chars=34)
        self.page_no = Gtk.Label(width_chars=9)
        self.percent = Gtk.Label(width_chars=6, xalign=1)
        self.scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 1, 0.001)
        self.scale.set_draw_value(False)
        self.scale.set_can_focus(False)
        self.scale.connect("change-value", self._on_scale)
        self.footer.pack_start(self.where, False, False, 0)
        self.footer.pack_start(self.scale, True, True, 0)
        self.footer.pack_start(self.page_no, False, False, 0)
        self.footer.pack_start(self.percent, False, False, 0)

        paned = Gtk.Paned(position=310)
        paned.pack1(self.side, False, False)
        paned.pack2(self.reader_stack, True, False)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.pack_start(paned, True, True, 0)
        page.pack_start(self.footer, False, False, 0)
        return page

    @staticmethod
    def _hint(text):
        label = Gtk.Label(label=text, justify=Gtk.Justification.CENTER, wrap=True, margin=24)
        label.show()
        return label

    def _appearance(self):
        s = self.lib.settings
        grid = Gtk.Grid(row_spacing=12, column_spacing=14, margin=16)

        def row(i, label, widget):
            lab = Gtk.Label(label=label, xalign=0)
            grid.attach(lab, 0, i, 1, 1)
            grid.attach(widget, 1, i, 1, 1)
            return lab, widget
        swatches, group = Gtk.Box(spacing=8), None
        for key, tip in (("light", "Sáng"), ("sepia", "Giấy"), ("dark", "Tối"), ("black", "Đen")):
            b = Gtk.RadioButton(label="Aa", tooltip_text=tip, draw_indicator=False, group=group)
            group = group or b
            for c in ("theme-swatch", f"theme-{key}"):
                b.get_style_context().add_class(c)
            b.set_active(s["theme"] == key)
            b.connect("toggled", lambda w, k=key: w.get_active() and self._look("theme", k))
            swatches.pack_start(b, False, False, 0)
        row(0, "Nền", swatches)

        self.zoom_label = Gtk.Label(width_chars=6)
        zoom = Gtk.Box(spacing=6)
        for icon, d in (("zoom-out-symbolic", -1), ("zoom-in-symbolic", 1)):
            b = icon_button(icon, "Nhỏ hơn" if d < 0 else "Lớn hơn")
            b.connect("clicked", lambda _, d=d: self.zoom(d))
            zoom.pack_start(b, False, False, 0)
            if d < 0:
                zoom.pack_start(self.zoom_label, False, False, 0)
        row(1, "Cỡ chữ", zoom)

        self._web_only = []
        fonts = Gtk.ComboBoxText()
        fonts.append("", "Theo sách")
        installed = {f.get_name() for f in self.get_pango_context().list_families()}
        names = [f for f in ("Noto Serif", "Noto Sans", "Literata", "Bookerly", "Merriweather", "Lora", "Georgia",
                             "Cambria", "Palatino Linotype", "Segoe UI", "Times New Roman", "Liberation Serif", "DejaVu Serif", "Ubuntu", "Roboto", "Open Sans",
                             "Arial", "Liberation Sans")
                 if f in installed and not (WIN and f == "Georgia")]     # its Vietnamese accents come out misplaced
        if s["font"] and s["font"] not in names:
            names.append(s["font"])
        for f in names:
            fonts.append(f, f)
        fonts.set_active_id(s["font"])
        fonts.connect("changed", lambda w: self._look("font", w.get_active_id() or ""))
        self._web_only += row(2, "Phông chữ", fonts)

        def slider(i, label, key, lo, hi, step, digits):
            w = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lo, hi, step)
            w.set_digits(digits)
            w.set_value(s[key])
            w.set_value_pos(Gtk.PositionType.RIGHT)
            w.set_size_request(230, -1)
            w.connect("value-changed", lambda w: self._look(key, round(w.get_value(), digits) if digits
                                                            else int(w.get_value())))
            self._web_only.extend(row(i, label, w))
        slider(3, "Giãn dòng", "line_height", 1.2, 2.4, 0.1, 1)
        slider(4, "Rộng cột", "width", 480, 1200, 20, 0)
        mode = Gtk.ComboBoxText()
        mode.append("1", "Lật trang")
        mode.append("0", "Cuộn dọc")
        mode.set_active_id(str(int(s["paged"])))
        mode.connect("changed", lambda w: self._look("paged", w.get_active_id() == "1"))
        self._web_only += row(5, "Cách đọc", mode)
        grid.show_all()
        return grid

    # -------------------------------------------------------------- library
    def refresh(self):
        self._refresh_timer = 0
        query, view, counts = self.search.get_text(), self.nav.view, self.lib.counts()
        on_kindle = ()
        if self.kindle.device:
            on_kindle = {r["id"] for r in self.lib.books() if self.kindle.has(r)}
            counts["kindle"] = len(on_kindle)
        if view.startswith(("fmt:", "kindle")) and view not in counts:       # its last book went away
            view = self.nav.view = "all"
        self.nav.update(counts, self.lib.categories())
        rows = self.lib.books(query, self.lib.settings["sort"], view)
        if view == "kindle":
            rows = [r for r in rows if r["id"] in on_kindle]
        shown = (query, view, self.lib.settings["sort"])
        self.shelf.fill(rows, keep=shown == getattr(self, "_shown", None), on_kindle=on_kindle)
        self._shown = shown
        self.nothing.set_text("Không tìm thấy sách phù hợp" if query else EMPTY.get(view.split(":")[0], ""))
        self.shelf_stack.set_visible_child_name("grid" if rows else "empty" if view == "all" and not query else "nothing")
        return False

    def refresh_soon(self):
        if not self._refresh_timer:
            self._refresh_timer = GLib.timeout_add(400, self.refresh)

    def _sort(self, key):
        self.lib.set("sort", key)
        self.refresh()

    def _set_layout(self, name):
        self.lib.set("layout", name)
        self.shelf.set_layout(name)

    def _open_first(self):
        if len(self.shelf.store):
            self.open_book(self.shelf.store[0][0])

    def _popup(self, items, event=None, anchor=None):
        """items: (label, action), (label, action, checked), (label, [items]) or None for a separator"""
        def build(entries):
            menu = Gtk.Menu()
            for e in entries:
                if e is None:
                    menu.append(Gtk.SeparatorMenuItem())
                    continue
                if len(e) == 3:
                    it = Gtk.CheckMenuItem(label=e[0], active=e[2])
                else:
                    it = Gtk.MenuItem(label=e[0])
                if e[1] is None:
                    it.set_sensitive(False)
                elif isinstance(e[1], list):
                    it.set_submenu(build(e[1]))
                else:
                    it.connect("activate", lambda _, f=e[1]: f())
                menu.append(it)
            return menu
        self._menu = menu = build(items)
        menu.attach_to_widget(self)
        menu.show_all()
        if anchor:
            menu.popup_at_widget(anchor, Gdk.Gravity.NORTH_WEST, Gdk.Gravity.SOUTH_WEST, None)
        else:
            menu.popup_at_pointer(event)

    def _help_menu(self, button):
        self._popup([("Phím tắt", self._show_shortcuts), ("Giới thiệu ArcLibra", self._show_about)], anchor=button)

    def _show_settings(self):
        dlg = Gtk.Dialog(title="Cài đặt", transient_for=self, modal=True, default_width=560)
        box = dlg.get_content_area()
        box.set_properties(margin=20, spacing=12)

        def heading(text):
            label = Gtk.Label(label=f"<b>{text}</b>", use_markup=True, xalign=0)
            box.pack_start(label, False, False, 0)
        heading("Thư mục sách")
        folders = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        folders.set_placeholder(self._hint("Chưa theo dõi thư mục nào."))
        frame = Gtk.Frame()
        frame.add(folders)
        box.pack_start(frame, False, False, 0)

        def fill():
            for c in folders.get_children():
                folders.remove(c)
            for f in self.lib.folders():
                line = Gtk.Box(spacing=8, margin=6)
                line.pack_start(Gtk.Label(label=f, xalign=0, ellipsize=Pango.EllipsizeMode.MIDDLE, tooltip_text=f),
                                True, True, 4)
                rm = icon_button("list-remove-symbolic", "Ngừng theo dõi (sách đã thêm vẫn còn trong thư viện)",
                                 relief=Gtk.ReliefStyle.NONE)
                rm.connect("clicked", lambda _, f=f: (self.lib.remove_folder(f), fill()))
                line.pack_start(rm, False, False, 0)
                folders.add(line)
            folders.show_all()
        fill()
        buttons = Gtk.Box(spacing=8)
        for label, fn in (("Thêm thư mục…", lambda: (self.choose_folder(dlg), fill())),
                          ("Quét lại ngay", lambda: self.rescan(announce=True))):
            b = Gtk.Button(label=label)
            b.connect("clicked", lambda _, f=fn: f())
            buttons.pack_start(b, False, False, 0)
        box.pack_start(buttons, False, False, 0)
        heading("Sắp xếp sách theo")
        sort = Gtk.ComboBoxText(halign=Gtk.Align.START)
        for key, label in SORTS:
            sort.append(key, label)
        sort.set_active_id(self.lib.settings["sort"])
        sort.connect("changed", lambda w: self._sort(w.get_active_id()))
        box.pack_start(sort, False, False, 0)
        dlg.show_all()

    def _ask_name(self, title, text=""):
        dlg = Gtk.Dialog(title=title, transient_for=self, modal=True, resizable=False)
        dlg.add_buttons("Huỷ", Gtk.ResponseType.CANCEL, "Lưu", Gtk.ResponseType.OK)
        dlg.set_default_response(Gtk.ResponseType.OK)
        entry = Gtk.Entry(text=text, activates_default=True, width_chars=32, margin=16, max_length=80,
                          placeholder_text="Tên danh mục")
        dlg.get_content_area().add(entry)
        dlg.show_all()
        name = " ".join(entry.get_text().split()) if dlg.run() == Gtk.ResponseType.OK else ""
        dlg.destroy()
        return name

    def _new_category(self, book_id=None):
        name = self._ask_name("Thêm danh mục")
        if name:
            category = self.lib.add_category(name)
            if book_id:
                self.lib.set_category(book_id, category, True)
        self.refresh()

    def _category_menu(self, category_id, event):
        name = dict(self.lib.categories())[category_id]

        def rename():
            new = self._ask_name("Đổi tên danh mục", name)
            if new and not self.lib.rename_category(category_id, new):
                self.notify_user(f"Đã có danh mục {new}.")
            self.refresh()

        def remove():
            dlg = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.QUESTION,
                                    text=f"Xoá danh mục {name}?", secondary_text="Sách trong danh mục vẫn còn trong thư viện.")
            dlg.add_buttons("Huỷ", Gtk.ResponseType.CANCEL, "Xoá danh mục", Gtk.ResponseType.OK)
            ok = dlg.run() == Gtk.ResponseType.OK
            dlg.destroy()
            if ok:
                self.lib.remove_category(category_id)
                if self.nav.view == f"cat:{category_id}":
                    self.nav.view = "all"
                self.refresh()
        self._popup([("Đổi tên…", rename), ("Xoá danh mục…", remove)], event)

    def _show_shortcuts(self):
        dlg = Gtk.Dialog(title="Phím tắt", transient_for=self, modal=True, resizable=False)
        grid = Gtk.Grid(row_spacing=10, column_spacing=28, margin=20)
        for i, (keys, what) in enumerate(SHORTCUTS):
            grid.attach(Gtk.Label(label=f"<b>{GLib.markup_escape_text(keys)}</b>", use_markup=True, xalign=0), 0, i, 1, 1)
            grid.attach(Gtk.Label(label=what, xalign=0), 1, i, 1, 1)
        dlg.get_content_area().add(grid)
        dlg.show_all()

    def _show_about(self):
        dlg = Gtk.AboutDialog(program_name="ArcLibra", version=__version__, logo_icon_name="arclibra",
                              comments="Thư viện và trình đọc ebook offline cho Linux và Windows.", transient_for=self, modal=True)
        dlg.connect("response", lambda d, _: d.destroy())
        dlg.show()

    def _book_menu(self, book_id, event):
        if book_id is None:
            return self._popup([("Sắp xếp theo", [(label, lambda k=key: self._sort(k)) for key, label in SORTS]),
                                ("Quét lại thư mục", lambda: self.rescan(announce=True))], event)
        row, mine = self.lib.book(book_id), self.lib.book_categories(book_id)

        def then(fn, *args, toast=None):
            def act():
                fn(*args)
                self.refresh()
                if toast:
                    self.notify_user(toast)
            return act

        def reveal():
            if WIN:
                import subprocess
                subprocess.Popen(f'explorer /select,"{os.path.normpath(row["path"])}"')
                return
            uri = Gio.File.new_for_path(row["path"]).get_uri()
            try:
                Gio.bus_get_sync(Gio.BusType.SESSION).call_sync(
                    "org.freedesktop.FileManager1", "/org/freedesktop/FileManager1", "org.freedesktop.FileManager1",
                    "ShowItems", GLib.Variant("(ass)", ([uri], "")), None, Gio.DBusCallFlags.NONE, 3000, None)
            except GLib.Error:
                Gtk.show_uri_on_window(self, Gio.File.new_for_path(os.path.dirname(row["path"])).get_uri(),
                                       Gdk.CURRENT_TIME)
        show = ("Hiện trong trình quản lý file", reveal)
        if row["hidden"]:
            return self._popup([("Khôi phục vào thư viện", then(self.lib.restore, book_id)),
                                ("Đọc", lambda: self.open_book(book_id)), show], event)
        to_kindle = []
        if self.kindle.device:
            to_kindle = [("Đã có trong Kindle", None) if self.kindle.has(row) else
                         ("Gửi sang Kindle", lambda: self.kindle.send([book_id]))]
        cats = [(name, then(self.lib.set_category, book_id, i, i not in mine), i in mine)
                for i, name in self.lib.categories()]
        cats += ([None] if cats else []) + [("Danh mục mới…", lambda: self._new_category(book_id))]
        return self._popup([
            ("Đọc", lambda: self.open_book(book_id)),
            ("Bỏ khỏi yêu thích" if row["favorite"] else "Thêm vào yêu thích",
             then(self.lib.set_favorite, book_id, not row["favorite"])),
            ("Danh mục", cats), ("Sửa thông tin…", lambda: self._edit_metadata(book_id)), *to_kindle, None, show,
            ("Xoá khỏi thư viện", then(self.lib.hide, book_id,
                                       toast="Đã chuyển vào mục Đã xoá. File sách vẫn còn trên máy."))], event)

    def _edit_metadata(self, book_id):
        from .metadata import edit
        if edit(self, self.lib, self.lib.book(book_id), self._pick_picture):
            self.shelf.cell.forget(book_id)
            self.refresh()
            self._scan_metadata()

    def _pick_picture(self, parent):
        dlg = Gtk.FileChooserNative.new("Chọn ảnh bìa", parent, Gtk.FileChooserAction.OPEN, "Chọn", "Huỷ")
        flt = Gtk.FileFilter()
        flt.set_name("Ảnh")
        flt.add_pixbuf_formats()
        dlg.add_filter(flt)
        path = dlg.get_filename() if dlg.run() == Gtk.ResponseType.ACCEPT else None
        dlg.destroy()
        return path

    def choose_folder(self, parent=None):
        dlg = Gtk.FileChooserNative.new("Chọn thư mục sách", parent or self, Gtk.FileChooserAction.SELECT_FOLDER, "Chọn", "Huỷ")
        self._start_in_books(dlg)
        if dlg.run() == Gtk.ResponseType.ACCEPT:
            self.lib.add_folder(dlg.get_filename())
            self.rescan(announce=True)
        dlg.destroy()

    def _start_in_books(self, chooser):
        folder = next((f for f in [DEFAULT_FOLDER, *self.lib.folders()] if f and os.path.isdir(f)), None)
        if folder:
            chooser.set_current_folder(folder)

    def add_files(self):
        self.open_paths(self._pick("Thêm sách", "Thêm"), read=False)

    def choose_files(self):
        self.open_paths(self._pick("Mở sách", "Mở"))

    def _pick(self, title, accept):
        dlg = Gtk.FileChooserNative.new(title, self, Gtk.FileChooserAction.OPEN, accept, "Huỷ")
        self._start_in_books(dlg)
        dlg.set_select_multiple(True)
        flt = Gtk.FileFilter()
        flt.set_name("Ebook (EPUB, AZW3, MOBI, PDF)")
        for ext in EXTENSIONS:
            flt.add_pattern("*" + ext)
            flt.add_pattern("*" + ext.upper())
        dlg.add_filter(flt)
        files = dlg.get_filenames() if dlg.run() == Gtk.ResponseType.ACCEPT else []
        dlg.destroy()
        return files

    def _on_drop(self, w, ctx, x, y, data, info, when):
        paths = [Gio.File.new_for_uri(u).get_path() for u in data.get_uris() or []]
        self.open_paths([p for p in paths if p])

    def open_paths(self, paths, read=True):
        """One file opens at once (unless not `read`); several files or folders go to the library."""
        files = []
        for p in paths:
            if os.path.isdir(p):
                self.lib.add_folder(p)
                GLib.idle_add(lambda: self.rescan(announce=True) and False)
            else:
                files.append(p)
        if read and len(files) == 1:
            return self.open_file(files[0])
        added = 0
        for p in files:
            try:
                self._add_file(p)
                added += 1
            except (BookError, OSError) as e:
                self.notify_user(f"{os.path.basename(p)}: {e}")
        if added:
            self.refresh()
            self._scan_metadata()
            self.notify_user(f"Đã thêm {added} sách.")
        return None

    def _add_file(self, path, unhide=True):
        kind = sniff(path)
        fmt = EXTENSIONS.get(os.path.splitext(path)[1].lower(), kind.upper())
        return self.lib.add(path, fmt, display_name(path), unhide=unhide)

    def rescan(self, announce=False):
        """Compare watched folders with the database, off the UI thread."""
        folders = self.lib.folders()
        if self._scanning:
            return
        self._scanning = True
        known = {r["path"]: r for r in self.lib.paths()}

        def work():
            from .scanner import walk
            found = walk(folders)
            present = {f[0] for f in found}
            exists = {p: p in present or os.path.exists(p) for p in known}
            GLib.idle_add(apply, found, exists)

        def apply(found, exists):
            self._scanning, changed, new = False, False, 0
            db = self.lib.db
            db.execute("BEGIN")
            for path, size, mtime in found:
                row = known.get(path)
                if row is None or row["size"] != size or row["mtime"] != mtime:
                    try:
                        self.lib.add(path, EXTENSIONS[os.path.splitext(path)[1].lower()], display_name(path))
                    except OSError:
                        continue
                    new += row is None
                    changed = True
            for path, ok in exists.items():
                current = self.lib.book(known[path]["id"])
                if current["path"] == path and bool(current["missing"]) == ok:
                    self.lib.set_missing(current["id"], not ok)
                    changed = True
            db.execute("COMMIT")
            if changed:
                self.refresh()
            if announce:
                self.notify_user(f"Đã thêm {new} sách mới." if new else "Không có sách mới.")
            self._scan_metadata()
            return False
        threading.Thread(target=work, daemon=True).start()

    def _scan_metadata(self):
        from .scanner import MetadataWorker
        jobs = [(r["id"], r["path"], "" if os.path.exists(self.lib.custom_cover(r["id"])) else self.lib.cover_path(r["id"]))
                for r in self.lib.unscanned()]
        if not jobs:
            return
        if self._worker is None:
            self._worker = MetadataWorker(lambda *a: GLib.idle_add(self._got_metadata, *a),
                                          lambda: GLib.idle_add(self._metadata_done))
        self.spinner.start()
        self._worker.submit(jobs)

    def _got_metadata(self, book_id, result):
        if result and "error" not in result:
            self.lib.set_metadata(book_id, result["title"], result["author"])
        else:
            self.lib.mark_scanned(book_id)      # keep the filename as title
        self.shelf.cell.forget(book_id)
        if self.reader is None:
            self.refresh_soon()
        return False

    def _metadata_done(self):
        self.spinner.stop()
        return False

    # --------------------------------------------------------------- reader
    def web(self):
        if self._web is None:
            if WIN:
                from .webview2 import WebReader
            else:
                from .webview import WebReader
            self._web = self._adopt(WebReader(self.lib.settings), "web")
        return self._web

    def pdf(self):
        if self._pdf is None:
            from .pdfview import PdfReader
            self._pdf = self._adopt(PdfReader(self.lib.settings), "pdf")
        return self._pdf

    def _adopt(self, reader, name):
        reader.on_position, reader.on_zoom, reader.on_error = self._on_position, self.zoom, self.notify_user
        reader.on_key = self._on_web_key
        self.reader_stack.add_named(reader, name)
        reader.show_all()
        return reader

    def open_book(self, book_id):
        self.open_file(self.lib.book(book_id)["path"], unhide=False)

    def open_file(self, path, unhide=True):
        path = os.path.abspath(path)
        if self.reader:
            self._save_position()
        password = None
        while True:
            try:
                kind = sniff(path)
                if kind == "pdf":
                    from .formats.pdf import PdfDocument
                    book = PdfDocument(path, password)
                else:
                    book = open_reflowable(path, kind)
                break
            except PasswordRequired:
                password = self._ask_password(path, password is not None)
                if password is None:
                    return
            except BookError as e:
                self.notify_user(f"{os.path.basename(path)}: {e}")
                return
        bench("book parsed")
        self._close_reader()
        self.book_id = self._add_file(path, unhide)
        self.lib.mark_opened(self.book_id)
        row = self.lib.book(self.book_id)
        if not row["scanned"] and not row["edited"] and row["title"] == display_name(path):
            self.lib.db.execute("UPDATE books SET title=?, author=? WHERE id=?", (book.title, book.author, self.book_id))
        self.reader = self.pdf() if kind == "pdf" else self.web()
        title, author = (row["title"], row["author"]) if row["edited"] else (book.title, book.author)
        self.reader_bar.set_title(title)
        self.reader_bar.set_subtitle(author or None)
        self.set_title(f"{title} - ArcLibra")
        for w in self._web_only:
            w.set_visible(kind != "pdf")
        self.find_entry.set_text("")
        self.find_store.clear()
        self.find_status.set_text("")
        self._toc_ready = False
        self.reader_stack.set_visible_child(self.reader)
        self.pages.set_visible_child_name("reader")
        self.headers.set_visible_child_name("reader")
        self.reader.open(book, row["location"])
        self._zoom_text()
        self._fill_marks()
        self.side_btn.set_active(self.lib.settings["sidebar"])
        if self.side_btn.get_active():
            GLib.idle_add(self._fill_toc)
        self.set_focus(None)

    def _ask_password(self, path, retry):
        dlg = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.QUESTION,
                                buttons=Gtk.ButtonsType.OK_CANCEL,
                                text="Mật khẩu chưa đúng, thử lại" if retry else "File PDF này có mật khẩu",
                                secondary_text=os.path.basename(path))
        entry = Gtk.Entry(visibility=False, activates_default=True, margin_start=20, margin_end=20)
        dlg.get_content_area().add(entry)
        dlg.set_default_response(Gtk.ResponseType.OK)
        dlg.show_all()
        ok, text = dlg.run() == Gtk.ResponseType.OK, entry.get_text()
        dlg.destroy()
        return text if ok else None

    def _close_reader(self):
        if self._save_timer:
            GLib.source_remove(self._save_timer)
            self._save_timer = 0
        if self.reader:
            self.reader.close()
        self.reader = None

    def close_book(self):
        if self.reader:
            self._save_position()
        self._close_reader()
        if self._fullscreen:
            self.toggle_fullscreen()
        self.book_id = None
        self.set_title("ArcLibra")
        self.pages.set_visible_child_name("library")
        self.headers.set_visible_child_name("library")
        self.refresh()
        self.shelf.view.grab_focus()
        self.start_background()
        self._scan_metadata()            # books opened directly still need a cover

    def _on_position(self, *a):
        if not self.reader:
            return
        title, page = self.reader.position_label()
        p = self.reader.progress
        self.where.set_text(title)
        self.where.set_tooltip_text(title)
        self.page_no.set_text(page)
        self.percent.set_text(f"{p * 100:.1f}%")
        self._quiet = True
        self.scale.set_value(p)
        self._quiet = False
        if BENCH and not getattr(self, "_benched", None):
            self._benched = True
            bench("first page laid out")
        if self.side.get_visible():
            self._mark_toc()
        if not self._save_timer:
            self._save_timer = GLib.timeout_add(1500, self._save_position)

    def _save_position(self):
        if self._save_timer:
            GLib.source_remove(self._save_timer)
            self._save_timer = 0
        if self.reader and self.book_id:
            self.lib.save_position(self.book_id, self.reader.location(), self.reader.progress)
        return False

    def _on_scale(self, scale, how, value):
        if self.reader and not self._quiet:
            self.reader.goto_progress(min(1.0, max(0.0, value)))
        return False

    def _jump(self, target):
        if self.reader and target:
            self.reader.goto(target)
            self.set_focus(None)

    def _look(self, key, value):
        self.lib.set(key, value)
        for r in (self._web, self._pdf):
            if r:
                r.apply_settings()
        self._zoom_text()

    def zoom(self, direction):
        if not self.reader:
            return
        if self.reader.kind == "pdf":
            self.reader.zoom(direction)
        else:
            z = 1.0 if not direction else round(min(3.0, max(0.6, self.lib.settings["zoom"] + 0.05 * direction)), 2)
            self._look("zoom", z)
        self._zoom_text()

    def _zoom_text(self):
        z = self.reader._zoom if self.reader and self.reader.kind == "pdf" else self.lib.settings["zoom"]
        self.zoom_label.set_text(f"{z * 100:.0f}%")

    def toggle_fullscreen(self):
        self.unfullscreen() if self._fullscreen else self.fullscreen()

    def _on_state(self, w, ev):
        self._fullscreen = bool(ev.new_window_state & Gdk.WindowState.FULLSCREEN)
        self.footer.set_visible(not self._fullscreen)
        if WIN:
            self.headers.set_visible(not self._fullscreen)
        if ev.changed_mask & Gdk.WindowState.MAXIMIZED:
            self.lib.set("maximized", bool(ev.new_window_state & Gdk.WindowState.MAXIMIZED))

    # -------------------------------------------------------------- sidebar
    def _on_sidebar(self, btn):
        on = btn.get_active()
        self.side.set_visible(on)
        self.lib.set("sidebar", on)
        if on:
            self._fill_toc()
        elif self.reader:
            self.reader.cancel_search()

    def show_side(self, name):
        if self.side_btn.get_active() and self.side_stack.get_visible_child_name() == name and name != "find":
            return self.side_btn.set_active(False)
        self.side_btn.set_active(True)
        self.side_stack.set_visible_child_name(name)
        if name == "find":
            if self.reader and hasattr(self.reader, "release_focus"):
                self.reader.release_focus()
            self.find_entry.grab_focus()
        return None

    def _fill_toc(self):
        if not self.reader or self._toc_ready:
            return False
        self._toc_ready, self._toc_iters = True, []
        self.toc_view.set_model(None)
        self.toc_store.clear()
        stack = []
        for i, (level, title, target) in enumerate(self.reader.toc):
            del stack[level:]
            it = self.toc_store.append(stack[-1] if stack else None, [title, target or "", i])
            stack.append(it)
            self._toc_iters.append(it)
        self.toc_view.set_model(self.toc_store)
        if len(self._toc_iters) < 300:
            self.toc_view.expand_all()
        self._toc_marked = None
        self._mark_toc()
        return False

    def _mark_toc(self):
        i = self.reader.toc_index()
        if self._toc_ready and i is not None and i != self._toc_marked:
            self._toc_marked = i
            path = self.toc_store.get_path(self._toc_iters[i])
            self.toc_view.expand_to_path(path)
            self.toc_view.get_selection().select_path(path)
            GLib.idle_add(lambda: self.toc_view.scroll_to_cell(path, None, True, 0.4, 0) and False)

    def _fill_marks(self):
        for c in self.marks.get_children():
            self.marks.remove(c)
        for m in self.lib.bookmarks(self.book_id):
            row, box = Gtk.ListBoxRow(), Gtk.Box(spacing=8, margin=8)
            row.location = m["location"]
            box.pack_start(Gtk.Label(label=m["label"], xalign=0, wrap=True, max_width_chars=30), True, True, 0)
            box.pack_start(Gtk.Label(label=f"{m['progress'] * 100:.0f}%"), False, False, 0)
            rm = icon_button("edit-delete-symbolic", "Xoá dấu trang", relief=Gtk.ReliefStyle.NONE)
            rm.connect("clicked", lambda _, i=m["id"]: (self.lib.remove_bookmark(i), self._fill_marks()))
            box.pack_start(rm, False, False, 0)
            row.add(box)
            self.marks.add(row)
        self.marks.show_all()

    def add_bookmark(self):
        if not self.reader:
            return
        book, location, progress = self.book_id, self.reader.location(), self.reader.progress
        title = self.reader.position_label()[0]

        def save(text):
            if title and text.startswith(title):
                text = text[len(title):].strip()
            label = "\n".join(filter(None, (title, text))) or f"{progress * 100:.1f}%"
            self.lib.add_bookmark(book, location, label, progress)
            if self.book_id == book:
                self._fill_marks()
            self.notify_user("Đã đánh dấu trang.")
        self.reader.snippet(save)

    def _find(self):
        self.find_store.clear()
        query = self.find_entry.get_text().strip()
        if not self.reader:
            return
        if len(query) < 2:
            self.reader.cancel_search()
            self.find_status.set_text("")
            return
        self.find_status.set_text("Đang tìm…")
        esc = GLib.markup_escape_text
        flat = " ".join

        def results(rows):
            for title, before, hit, after, target in rows:
                pre = flat(before.split()) + (" " if before[-1:].isspace() else "")
                post = (" " if after[:1].isspace() else "") + flat(after.split())
                self.find_store.append([f"<small>{esc(title)}</small>\n{esc(pre)}<b>{esc(hit)}</b>{esc(post)}", target])

        def done(n, capped):
            self.find_status.set_text(f"{n} kết quả đầu tiên" if capped else f"{n} kết quả" if n else "Không tìm thấy")
        self.reader.search(query, results, done)

    # ---------------------------------------------------------------- input
    def _on_key(self, w, ev):
        ctrl, alt = ev.state & Gdk.ModifierType.CONTROL_MASK, ev.state & Gdk.ModifierType.MOD1_MASK
        key = Gdk.keyval_name(Gdk.keyval_to_lower(ev.keyval)) or ""
        focus = self.get_focus()
        if focus and focus.get_ancestor(Gtk.Popover):
            return False                 # arrows and Esc belong to the open popover
        return self._key(key, ctrl, alt, ev.state & Gdk.ModifierType.SHIFT_MASK, ev)

    def _on_web_key(self, key, ctrl, alt, shift):
        """Key pressed while WebView2 has the keyboard."""
        self.set_focus(None)
        self._key(WEB_KEYS.get(key, key.lower() if len(key) == 1 else key), ctrl, alt, shift)

    def _key(self, key, ctrl, alt, shift, ev=None):
        if ctrl and key == "o":
            self.choose_files()
        elif ctrl and key in ("q", "w"):
            self.close()
        elif self.reader is None:
            if ctrl and key == "f":
                self.search.grab_focus()
            elif key == "Escape" and self.search.get_text():
                self.search.set_text("")
            elif not isinstance(self.get_focus(), Gtk.Entry) and not ctrl and not alt and len(key) == 1:
                self.search.grab_focus_without_selecting()
                return self.search.handle_event(ev)
            else:
                return False
        elif ctrl:
            action = {"f": lambda: self.show_side("find"), "t": lambda: self.show_side("toc"), "d": self.add_bookmark,
                      "plus": lambda: self.zoom(1), "equal": lambda: self.zoom(1), "KP_Add": lambda: self.zoom(1),
                      "minus": lambda: self.zoom(-1), "KP_Subtract": lambda: self.zoom(-1), "0": lambda: self.zoom(0),
                      "Right": lambda: self.reader.step_chapter(1), "Left": lambda: self.reader.step_chapter(-1),
                      "Home": lambda: self.reader.goto_progress(0), "End": lambda: self.reader.goto_progress(1)}
            if isinstance(self.get_focus(), Gtk.Entry) and key in ("Left", "Right", "Home", "End"):
                return False
            if key == "c" and self.reader.kind == "pdf" and not isinstance(self.get_focus(), Gtk.Entry):
                self.reader.copy()
            elif key in action:
                action[key]()
            else:
                return False
        elif alt and key == "Left":
            self.reader.history_back()
        elif key == "F11":
            self.toggle_fullscreen()
        elif key == "Escape":
            if self._fullscreen:
                self.toggle_fullscreen()
            elif self.side_btn.get_active():
                self.side_btn.set_active(False)
            else:
                self.close_book()
        elif isinstance(self.get_focus(), Gtk.Entry):
            return False
        else:
            if key in ("Right", "Page_Down", "KP_Page_Down") or key == "space" and not shift:
                self.reader.turn(1)
            elif key in ("Left", "Page_Up", "KP_Page_Up", "BackSpace", "space"):
                self.reader.turn(-1)
            elif key in ("Down", "Up"):
                self.reader.line(1 if key == "Down" else -1)
            else:
                return False
        return True

    def notify_user(self, text):
        self.toast_label.set_text(str(text))
        self.toast.show()
        if WIN:
            x, y = self.get_position()
            w, h = self.get_size()
            # GTK makes a window tall enough for its narrowest wrapping: fix the width first
            self.toast_label.set_size_request(-1, -1)
            self.toast_label.set_size_request(self.toast_label.get_preferred_width()[1], -1)
            mine = self.toast.get_preferred_size()[1]
            mine.height = self.toast.get_preferred_height_for_width(mine.width)[1]
            self.toast.resize(mine.width, mine.height)
            self.toast.move(x + (w - mine.width) // 2, y + h - mine.height - 20)
        if self._toast_timer:
            GLib.source_remove(self._toast_timer)

        def hide():
            self._toast_timer = 0
            self.toast.hide()
            return False
        self._toast_timer = GLib.timeout_add(4500, hide)

    # ------------------------------------------------------------ lifecycle
    def start_background(self):
        """Work that waits until the window is usable."""
        if getattr(self, "_started", False):
            return
        self._started = True
        GLib.timeout_add(150, lambda: self.web() and False)      # warm up the web engine
        GLib.timeout_add(600, lambda: self.rescan() and False)
        GLib.timeout_add(700, lambda: self.kindle.start() and False)

    def _on_close(self, *a):
        if self.reader:
            self._save_position()
        if not self._fullscreen and not self.is_maximized():
            self.lib.set("window", list(self.get_size()))
        if self._worker:
            self._worker.stop()
        self.kindle.shutdown()
        return False


class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=os.environ.get("ARCLIBRA_APP_ID", APP_ID),
                         flags=Gio.ApplicationFlags.HANDLES_OPEN)
        self.window = None

    def do_startup(self):
        Gtk.Application.do_startup(self)
        css = Gtk.CssProvider()
        css.load_from_path(os.path.join(DATA, "app.css"))
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        Gtk.IconTheme.get_default().append_search_path(DATA)
        if WIN:
            from gi.repository import GdkPixbuf
            Gtk.Window.set_default_icon_list([GdkPixbuf.Pixbuf.new_from_file_at_size(
                os.path.join(DATA, "arclibra.svg"), n, n) for n in (16, 24, 32, 48, 256)])

    def _ensure(self):
        if self.window is None:
            self.window = Window(self, Library())
            self.window.connect("destroy", lambda *_: setattr(self, "window", None))
            self.window.connect_after("draw", self._first_draw)
        return self.window

    def _first_draw(self, w, cr):
        if BENCH and not getattr(self, "_drawn", False):
            self._drawn = True
            bench("first frame")

    def do_activate(self):
        w = self._ensure()
        if w.reader is None:
            w.refresh()
            w.shelf.view.grab_focus()
            w.start_background()
        w.present()

    def do_open(self, files, n, hint):
        w = self._ensure()
        w.open_paths([f.get_path() for f in files if f.get_path()])
        if w.reader is None:
            w.refresh()
            w.start_background()
        w.present()


def main():
    if sys.stderr is None:               # windowed Windows app: keep errors somewhere
        from .library import data_dir
        sys.stderr = sys.stdout = open(os.path.join(data_dir(), "log.txt"), "w", encoding="utf-8", buffering=1)
    GLib.set_prgname("arclibra")
    GLib.set_application_name("ArcLibra")
    return App().run(sys.argv)
