"""Edit Metadata dialog. Changes live in the library; the book file itself is never modified."""
import datetime
import os
import re

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GdkPixbuf, Gtk  # noqa: E402

from . import pictures  # noqa: E402
from .formats import BookError, open_reflowable, sniff  # noqa: E402


def parse_date(text):
    """'2024', '2024-05', '2024-05-18', '05/2024' or '18/05/2024' -> ISO; '' stays ''; None when it is no date."""
    text = text.strip()
    if not text:
        return ""
    m = re.fullmatch(r"(\d{4})(?:[-/.](\d{1,2})(?:[-/.](\d{1,2}))?)?", text)
    parts = m and m.groups()
    if not m:
        m = re.fullmatch(r"(?:(\d{1,2})[-/.])?(\d{1,2})[-/.](\d{4})", text)
        parts = m and m.groups()[::-1]
    if not parts:
        return None
    numbers = [int(p) for p in parts if p]
    try:
        datetime.date(*(numbers + [1, 1])[:3])
    except ValueError:
        return None
    return "-".join(f"{n:0{w}d}" for n, w in zip(numbers, (4, 2, 2)))


def show_date(iso):
    return "/".join(reversed(iso.split("-")))


def tidy_date(text):
    """Date written in a book file as ISO; '' when absent or calibre's 'unknown' (year 101)."""
    try:
        when = datetime.datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
        if when.year < 1000:
            return ""
        return (when.astimezone() if when.tzinfo else when).date().isoformat()
    except (ValueError, OverflowError, OSError):
        return parse_date(text[:10]) or ""


def from_file(path):
    """(publisher, published) stored in the book itself."""
    try:
        kind = sniff(path)
        if kind == "pdf":
            return "", ""
        book = open_reflowable(path, kind)
        try:
            return book.publisher, tidy_date(book.published)
        finally:
            book.close()
    except BookError:
        return "", ""


def edit(parent, library, row, pick_picture):
    """Show the dialog; True when something was saved or reset. pick_picture(parent) -> path | None"""
    publisher, published = (row["publisher"], row["published"]) if row["edited"] else from_file(row["path"])
    dlg = Gtk.Dialog(title="Sửa thông tin sách", transient_for=parent, modal=True, default_width=640)
    if row["edited"]:
        dlg.add_button("Lấy lại thông tin gốc", Gtk.ResponseType.REJECT)
    dlg.add_buttons("Huỷ", Gtk.ResponseType.CANCEL, "Lưu", Gtk.ResponseType.OK)
    dlg.set_default_response(Gtk.ResponseType.OK)
    save = dlg.get_widget_for_response(Gtk.ResponseType.OK)
    save.get_style_context().add_class("suggested-action")
    area = dlg.get_content_area()
    area.set_properties(margin=16, spacing=12)
    body = Gtk.Box(spacing=20)
    area.pack_start(body, True, True, 0)

    left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    image = Gtk.Image()
    image.set_size_request(180, 260)
    left.pack_start(image, False, False, 0)
    change = Gtk.Button(label="Đổi ảnh bìa…")
    left.pack_start(change, False, False, 0)
    body.pack_start(left, False, False, 0)

    def show(data):
        pixbuf = data and pictures.fit(data, 180, 260)
        if pixbuf:
            image.set_from_pixbuf(pixbuf)
        else:
            image.set_from_icon_name("image-missing", Gtk.IconSize.DIALOG)
        return bool(pixbuf)
    current = library.cover_path(row["id"])
    chosen = [None]
    if os.path.exists(current):
        with open(current, "rb") as f:
            show(f.read())
    else:
        show(None)

    grid = Gtk.Grid(row_spacing=10, column_spacing=12)
    entries = {}
    for i, (name, label, value, hint) in enumerate((
            ("title", "Tên sách", row["title"], ""), ("author", "Tác giả", row["author"], "Nhiều người: cách nhau bằng &"),
            ("publisher", "Nhà xuất bản", publisher, ""),
            ("published", "Ngày xuất bản", show_date(published), "18/05/2024 hoặc 2024"))):
        grid.attach(Gtk.Label(label=label, xalign=0), 0, i, 1, 1)
        entries[name] = Gtk.Entry(text=value, placeholder_text=hint, hexpand=True, activates_default=True, width_chars=34)
        grid.attach(entries[name], 1, i, 1, 1)
    note = Gtk.Label(xalign=0, wrap=True, max_width_chars=48)
    grid.attach(note, 0, 5, 2, 1)
    body.pack_start(grid, True, True, 0)
    plain = ("Thông tin mới dùng trong ArcLibra và được ghi vào bản gửi sang Kindle. File gốc trên máy giữ nguyên."
             + ("\nVới PDF, Kindle chỉ nhận tên sách mới." if row["path"].lower().endswith(".pdf") else ""))

    def check(*_):
        good_title = bool(entries["title"].get_text().strip())
        good_date = parse_date(entries["published"].get_text()) is not None
        save.set_sensitive(good_title and good_date)
        note.set_text("Tên sách không được để trống." if not good_title else plain if good_date else
                      "Ngày xuất bản chưa đúng. Ví dụ: 18/05/2024, 05/2024 hoặc 2024.")
    for e in entries.values():
        e.connect("changed", check)
    check()

    def pick(*_):
        path = pick_picture(dlg)
        if not path:
            return
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError:
            data = b""
        if show(data):
            chosen[0] = data
        else:
            note.set_text("Không đọc được ảnh này. Chọn ảnh JPG hoặc PNG.")
            if chosen[0]:
                show(chosen[0])
            elif os.path.exists(current):
                image.set_from_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_size(current, 180, 260))
    change.connect("clicked", pick)
    dlg.show_all()
    entries["title"].grab_focus()
    answer = dlg.run()
    values = {k: " ".join(e.get_text().split()) for k, e in entries.items()}
    dlg.destroy()
    if answer == Gtk.ResponseType.REJECT:
        library.reset_metadata(row["id"])
        return True
    if answer != Gtk.ResponseType.OK:
        return False
    values["published"] = parse_date(values["published"]) or ""
    same = (values["title"], values["author"], values["publisher"], values["published"]) \
        == (row["title"], row["author"], publisher, published)
    if same and not chosen[0]:
        return False
    library.edit_metadata(row["id"], **values)
    if chosen[0]:
        with open(library.custom_cover(row["id"]), "wb") as f:
            f.write(pictures.jpeg(chosen[0], 1600, 2400))
        pictures.fit(chosen[0], pictures.GRID, 1000).savev(current, "png", ["compression"], ["3"])
    return True
