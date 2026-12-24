"""Drives the real window with generated books: python tests/smoke.py <output folder>. Needs a display."""
import os
import sys
import tempfile
import time
import traceback
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
out = os.path.abspath(sys.argv[1])
os.makedirs(out, exist_ok=True)
tmp = tempfile.mkdtemp()
os.environ.update(XDG_DATA_HOME=os.path.join(tmp, "data"), ARCLIBRA_BOOKS=os.path.join(tmp, "books"),
                  ARCLIBRA_APP_ID="io.github.arclibra.Smoke", ARCLIBRA_KINDLE=os.path.join(tmp, "kindle"))
os.makedirs(os.environ["ARCLIBRA_BOOKS"])
books = os.environ["ARCLIBRA_BOOKS"]

import cairo  # noqa: E402

import arclibra.app as A  # noqa: E402
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

WORDS = "Trời đã về khuya, gió thổi qua rặng tre đầu làng và ánh trăng rải bạc trên mặt sông. "


def make_epub(path, title, chapters=30):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("META-INF/container.xml", '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                   '<rootfiles><rootfile full-path="O/a.opf"/></rootfiles></container>')
        items = "".join(f'<item id="c{i}" href="chương {i}.xhtml" media-type="application/xhtml+xml"/>' for i in range(chapters))
        refs = "".join(f'<itemref idref="c{i}"/>' for i in range(chapters))
        z.writestr("O/a.opf", '<package xmlns="http://www.idpf.org/2007/opf" xmlns:dc="http://purl.org/dc/elements/1.1/">'
                   f'<metadata><dc:title>{title}</dc:title><dc:creator>Nguyễn Thử</dc:creator></metadata><manifest>'
                   f'<item id="n" href="t.ncx" media-type="application/x-dtbncx+xml"/>{items}</manifest>'
                   f'<spine toc="n">{refs}</spine></package>')
        nav = "".join(f'<navPoint><navLabel><text>Chương {i}</text></navLabel><content src="chương {i}.xhtml"/>'
                      f'<navPoint><navLabel><text>Phần {i}b</text></navLabel><content src="chương {i}.xhtml#mid"/></navPoint>'
                      "</navPoint>" for i in range(chapters))
        z.writestr("O/t.ncx", f'<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/"><navMap>{nav}</navMap></ncx>')
        z.writestr("O/s.css", "body { line-height: 9 !important; margin: 3em !important } #mid { color: teal }")
        for i in range(chapters):
            para = f"<p>{WORDS * 6}</p>"
            z.writestr(f"O/chương {i}.xhtml", '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>x</title>'
                       '<link rel="stylesheet" href="s.css"/><script>document.title = "HACKED"</script></head>'
                       f'<body onload="document.title=\'HACKED\'"><h1>Chương {i}</h1>{para * 12}'
                       f'<h2 id="mid">Phần giữa {i}</h2><p>Từ khoá Đặc Biệt số {i}. '
                       f'<a href="chương {(i + 5) % chapters}.xhtml#mid">nhảy tới</a></p>{para * 12}'
                       '<img src="http://127.0.0.1:1/track.png"/></body></html>')


def make_pdf(path, pages=40):
    s = cairo.PDFSurface(path, 595, 842)
    s.set_metadata(cairo.PDFMetadata.TITLE, "Tài liệu PDF")
    c = cairo.Context(s)
    for i in range(pages):
        s.add_outline(cairo.PDF_OUTLINE_ROOT, f"Page {i + 1}", f"page={i + 1} pos=[0 0]", 0)
        c.set_font_size(28)
        c.move_to(60, 100)
        c.show_text(f"Page number {i + 1} needle")
        c.show_page()
    s.finish()


def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        while Gtk.events_pending():
            Gtk.main_iteration()
        time.sleep(0.004)


def until(test, sec=15):
    end = time.time() + sec
    while time.time() < end:
        if test():
            return True
        pump(0.02)
    return False


def shot(name):
    pump(0.6)
    root = Gdk.get_default_root_window()
    pb = Gdk.pixbuf_get_from_window(root, 0, 0, root.get_width(), root.get_height())
    if pb:
        pb.savev(os.path.join(out, name + ".png"), "png", [], [])


failures = []


def check(name, ok, detail=""):
    print("ok  " if ok else "FAIL", name, detail, flush=True)
    if not ok:
        failures.append(name)


def js(reader, code):
    """Value of an expression in the page, as text."""
    got = []
    if A.WIN:
        reader._next += 1
        reader._results[reader._next] = lambda v: got.append(str(v))
        reader._do(reader._lib.wv_eval, code, reader._next)
    else:
        reader.view.evaluate_javascript(code, -1, None, None, None,
                                        lambda v, r: got.append(v.evaluate_javascript_finish(r).to_string()))
    until(lambda: got, 5)
    return got[0] if got else None


def run():
    make_epub(os.path.join(books, "Đường xa.epub"), "Đường xa")
    make_epub(os.path.join(books, "hai.epub"), "Cuốn hai", 5)
    make_pdf(os.path.join(books, "tài liệu.pdf"))
    app = A.App()
    app.register(None)
    app.activate()
    w = app.window
    w.unmaximize()
    w.resize(980, 660)
    check("default folder scanned", until(lambda: len(w.lib.books()) == 3 and not w.lib.unscanned(), 40),
          [r["title"] for r in w.lib.books()])
    check("PDF cover made", any(os.path.exists(w.lib.cover_path(r["id"])) for r in w.lib.books() if r["format"] == "PDF"))
    ids = {r["title"]: r["id"] for r in w.lib.books()}
    w.lib.set_favorite(ids["Đường xa"], True)
    w.refresh()
    shot("1-library")

    t = time.time()
    w.open_book(ids["Đường xa"])
    r = w.reader
    ok = until(lambda: r._loaded_path and r.pages > 1, 40)
    check("epub opens", ok, f"{(time.time() - t) * 1000:.0f} ms, page {r.page}/{r.pages}")
    pump(1)
    shot("2-epub")
    check("book script blocked", js(r, "document.title") == "x", js(r, "document.title"))
    line = js(r, "getComputedStyle(document.querySelector('p')).lineHeight + ' ' + getComputedStyle(document.body).lineHeight + ' ' + getComputedStyle(document.body).marginLeft")
    check("reader style beats book style", line.endswith(" 0px") and "144" not in line, line)
    p = r.page
    r.turn(1)
    check("page turn", until(lambda: r.page == p + 1), f"{p} -> {r.page}")
    shift = js(r, "String(Math.round(document.querySelector('h1').getBoundingClientRect().left / innerWidth))")
    check("page really moved", shift.startswith("-1") or shift == "0" and False, shift)
    n = r.pages
    for _ in range(n - p):
        r.turn(1)
        pump(0.05)
    check("next chapter", until(lambda: r.chapter == 1 and r.page == 1), f"{r.chapter} {r.page}")
    r.turn(-1)
    check("previous chapter ends on its last page", until(lambda: r.chapter == 0 and r.page == r.pages), f"{r.page}/{r.pages}")
    toc = r.toc
    r.goto(next(x[2] for x in toc if x[1] == "Phần 7b"))
    until(lambda: r.chapter == 7 and r._loaded_path)
    pump(1)
    seen = "(()=>{const b=document.querySelector('#mid').getBoundingClientRect();return String(b.left>=0&&b.right<=innerWidth&&b.top>=0&&b.bottom<=innerHeight)})()"
    check("contents entry lands on its heading", js(r, seen) == "true", f"page {r.page}/{r.pages}")
    js(r, "document.querySelector('a').click()")
    check("link followed", until(lambda: r.chapter == 12 and r._loaded_path), r.chapter)
    pump(0.8)
    r.history_back()
    check("back", until(lambda: r.chapter == 7 and r._loaded_path), r.chapter)
    hits, done = [], []
    r.search("dac biet", hits.extend, lambda n, capped: done.append(n))
    check("search", until(lambda: done) and done[0] == 30, done)
    r.goto(hits[20][4])
    until(lambda: r.chapter == 20 and r._loaded_path)
    pump(0.6)
    check("search hit selected", js(r, "String(getSelection())") == "Đặc Biệt", js(r, "String(getSelection())"))
    before = float(js(r, "String(document.querySelector('p').getBoundingClientRect().width * devicePixelRatio)"))
    text = float(js(r, "String(parseFloat(getComputedStyle(document.querySelector('p')).fontSize) * devicePixelRatio)"))
    for _ in range(6):
        w.zoom(1)
    pump(1.2)
    now = float(js(r, "String(parseFloat(getComputedStyle(document.querySelector('p')).fontSize) * devicePixelRatio)"))
    check("text size", now > text * 1.15, f"{text:.1f} -> {now:.1f}px, column was {before:.0f}")
    w._look("theme", "dark")
    pump(0.8)
    check("dark theme", js(r, "getComputedStyle(document.documentElement).backgroundColor") == "rgb(34, 37, 42)")
    w.add_bookmark()
    check("bookmark", until(lambda: len(w.lib.bookmarks(w.book_id)) == 1),
          [m["label"][:40] for m in w.lib.bookmarks(w.book_id)])
    w.show_side("toc")
    shot("3-dark-contents")
    w.side_btn.set_active(False)
    w._look("paged", False)
    pump(1)
    y = js(r, "String(scrollY)")
    r.turn(1)
    pump(0.8)
    check("scroll mode", js(r, "String(scrollY)") != y)
    w._look("paged", True)
    w._look("theme", "light")
    pump(0.8)
    check("resources from the network refused",
          js(r, "String(document.querySelector('img').naturalWidth)") == "0")
    where = r.location()
    w.close_book()
    w.open_book(ids["Cuốn hai"])
    check("second book", until(lambda: r.chapter == 0 and r._loaded_path and r.pages > 1), f"{r.page}/{r.pages}")
    pump(0.8)
    again = float(js(r, "String(parseFloat(getComputedStyle(document.querySelector('p')).fontSize) * devicePixelRatio)"))
    check("text size kept", abs(again - now) < 0.6, f"{again:.1f}")
    w.open_book(ids["Đường xa"])
    until(lambda: r._loaded_path and r.chapter == 20)
    check("position restored", r.location().split("#")[0] == where.split("#")[0], r.location())
    if A.WIN:
        keyboard(w, r)
    w.open_book(ids["Tài liệu PDF"])
    pump(2)
    shot("4-pdf")
    check("pdf", w.reader.kind == "pdf" and len(w.reader.toc) == 40, w.reader.position_label())
    done.clear()
    w.reader.search("needle", lambda rows: None, lambda n, capped: done.append(n))
    check("pdf search", until(lambda: done) and done[0] == 40, done)
    for name in ("sample.azw3", "sample.mobi"):         # made with calibre from make_epub()
        w.open_file(os.path.join(os.path.dirname(os.path.abspath(__file__)), "samples", name))
        r = w.reader
        ok = until(lambda: r._loaded_path and r.pages > 1)
        first = js(r, "document.body.innerText.trim().slice(0, 8)")
        r.goto(r.toc[-2][2])
        until(lambda: r._loaded_path)
        pump(0.8)
        check(name, ok and first == "Chương 0" and "Chương 3" in js(r, "document.body.innerText"),
              f"{first}, {len(r.toc)} contents entries, {r.location()}")
    w.close_book()
    plug_kindle(w, ids)
    w._set_layout("list")
    shot("5-list")
    unplug_kindle(w)
    broken = os.path.join(tmp, "bad.epub")
    with open(broken, "wb") as f:
        f.write(b"PK\x03\x04junk")
    w.open_file(broken)
    check("broken file explained", "bad.epub" in w.toast_label.get_text(), w.toast_label.get_text())
    shot("6-message")
    w.close()
    pump(0.5)


def plug_kindle(w, ids):
    """A folder that appears stands in for a Kindle being plugged in."""
    ticked = lambda: {row[A_ID] for row in w.shelf.store if row[A_TICK]}  # noqa: E731
    from arclibra import kindle
    from arclibra.shelf import COL_ID as A_ID, COL_KINDLE as A_TICK
    w.kindle.choose(w)
    check("no Kindle explained", "Chưa thấy Kindle" in w.toast_label.get_text() and not w.kindle.get_reveal_child())
    docs = os.path.join(tmp, "kindle", "documents")
    os.makedirs(os.path.join(tmp, "new"))
    os.makedirs(os.path.join(tmp, "new", "documents", "Nguyễn Thử"))
    with open(os.path.join(tmp, "new", "documents", "Nguyễn Thử", "Cuon hai - Nguyen Thu.azw3"), "wb") as f:
        f.write(b"x")
    os.rename(os.path.join(tmp, "new"), os.path.join(tmp, "kindle"))
    check("Kindle noticed, book ticked", until(lambda: ticked() == {ids["Cuốn hai"]}), w.kindle.label.get_text())
    w.kindle.send([ids["Tài liệu PDF"]])
    check("book sent", until(lambda: not w.kindle.sending and ids["Tài liệu PDF"] in ticked()), w.toast_label.get_text())
    check("file on the Kindle", os.path.getsize(os.path.join(docs, "tài liệu.pdf"))
          == os.path.getsize(os.path.join(books, "tài liệu.pdf")))
    w.kindle.send([ids["Đường xa"]])
    until(lambda: not w.kindle.sending, 90)
    pump(0.3)
    if kindle.converter():
        check("EPUB converted and sent", ids["Đường xa"] in ticked()
              and A.open_reflowable(os.path.join(docs, "Đường xa.azw3")).title == "Đường xa", w.toast_label.get_text())
    else:
        check("EPUB without calibre explained", "Calibre" in w.toast_label.get_text(), w.toast_label.get_text())
        check("long message fits", w.toast.get_allocated_height() < 160, w.toast.get_allocated_height())
    edit_metadata(w, ids["Cuốn hai"])
    w.nav.view = "kindle"
    w.refresh()
    check("Kindle view", len(w.shelf.store) == len(ticked()) >= 2, len(w.shelf.store))
    w.nav.view = "all"
    w.refresh()
    shot("10-kindle")
    GLib.timeout_add(1500, lambda: shot("11-kindle-choose") or [d.response(Gtk.ResponseType.CANCEL)
                     for d in Gtk.Window.list_toplevels() if type(d) is Gtk.Dialog and d.get_visible()] and False)
    w.kindle.choose(w)


def edit_metadata(w, book):
    from arclibra import metadata
    picture = os.path.join(tmp, "bìa.png")
    s = cairo.ImageSurface(cairo.FORMAT_RGB24, 400, 600)
    c = cairo.Context(s)
    c.set_source_rgb(0.1, 0.5, 0.3)
    c.paint()
    s.write_to_png(picture)

    def everything(widget):
        yield widget
        if isinstance(widget, Gtk.Container):
            for child in widget.get_children():
                yield from everything(child)

    def fill():
        dlg = next(d for d in Gtk.Window.list_toplevels() if type(d) is Gtk.Dialog and d.get_visible())
        entries = [e for e in everything(dlg) if isinstance(e, Gtk.Entry)]
        entries.sort(key=lambda e: e.get_allocation().y)
        entries[3].set_text("99/2024")
        check("wrong date refused", not dlg.get_widget_for_response(Gtk.ResponseType.OK).get_sensitive())
        for e, text in zip(entries, ("Cuốn hai (sửa)", "Lê Thử", "NXB Trẻ", "18/05/2024")):
            e.set_text(text)
        next(b for b in everything(dlg) if isinstance(b, Gtk.Button) and b.get_label() == "Đổi ảnh bìa…").clicked()
        shot("12-edit")
        dlg.response(Gtk.ResponseType.OK)
        return False
    w._pick_picture = lambda parent: picture
    GLib.timeout_add(600, fill)
    w._edit_metadata(book)
    row = w.lib.book(book)
    check("metadata saved", (row["title"], row["author"], row["publisher"], row["published"])
          == ("Cuốn hai (sửa)", "Lê Thử", "NXB Trẻ", "2024-05-18") and os.path.exists(w.lib.custom_cover(book)))
    check("still matched on the Kindle", w.kindle.has(row))


def unplug_kindle(w):
    os.rename(os.path.join(tmp, "kindle"), os.path.join(tmp, "gone"))
    check("Kindle unplugged", until(lambda: w.kindle.device is None and not w.kindle.get_reveal_child()
                                    and not any(row[9] for row in w.shelf.store)))


def keyboard(w, r):
    """Real key presses, delivered by Windows to the focused web view."""
    import ctypes
    user = ctypes.windll.user32

    def press(*codes):
        for c in codes:
            user.keybd_event(c, 0, 0, 0)
        for c in reversed(codes):
            user.keybd_event(c, 0, 2, 0)
        pump(0.7)
    w.present()
    pump(0.5)
    r.goto(r.book.chapters[3])
    until(lambda: r.chapter == 3 and r._loaded_path)
    r._lib.wv_focus(r._web, 1)
    pump(0.5)
    p = r.page
    press(0x27)
    check("right arrow turns the page", r.page == p + 1, f"{p} -> {r.page}")
    press(0x11, 0x27)
    check("ctrl+right next chapter", until(lambda: r.chapter == 4, 5), r.chapter)
    press(0x11, 0x46)
    check("ctrl+f opens search", w.side_btn.get_active() and w.side_stack.get_visible_child_name() == "find")
    for c in "GIUA":
        press(ord(c))
    check("typing goes to the search box", w.find_entry.get_text().lower() == "giua", w.find_entry.get_text())
    shot("7-search")
    w.look.present()
    shot("8-appearance")
    w.look.hide()
    w.side_btn.set_active(False)
    press(0x7A)
    check("F11", w._fullscreen)
    shot("9-fullscreen")
    w.toggle_fullscreen()
    pump(0.6)


try:
    run()
except BaseException:
    traceback.print_exc()
    failures.append("exception")
    shot("exception")
print("FAILED: " + ", ".join(failures) if failures else "ALL PASSED", flush=True)
os._exit(bool(failures))
