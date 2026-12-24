"""Run: python3 -m unittest discover -s tests"""
import os
import sqlite3
import struct
import sys
import tempfile
import threading
import unittest
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from arclibra.formats import BookError, html_to_text, normalise_html, open_reflowable, sniff  # noqa: E402
from arclibra.formats import mobi  # noqa: E402
from arclibra import kindle, library, pictures  # noqa: E402
from arclibra.metadata import parse_date, show_date, tidy_date  # noqa: E402
from arclibra.library import Library  # noqa: E402
from arclibra.text import fold, matcher  # noqa: E402
from gi.repository import GdkPixbuf  # noqa: E402


def make_epub(path):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("META-INF/container.xml",
                   '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
                   '<rootfile full-path="OEBPS/a.opf"/></rootfiles></container>')
        z.writestr("OEBPS/a.opf",
                   '<package xmlns="http://www.idpf.org/2007/opf" xmlns:dc="http://purl.org/dc/elements/1.1/">'
                   '<metadata><dc:title>Đạo Quân</dc:title><dc:creator>Dược Thiên Sầu</dc:creator></metadata><manifest>'
                   '<item id="n" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
                   '<item id="a" href="ch%201.xhtml" media-type="application/xhtml+xml"/>'
                   '<item id="b" href="ch2.xhtml" media-type="application/xhtml+xml"/></manifest>'
                   '<spine toc="n"><itemref idref="a"/><itemref idref="b"/></spine></package>')
        z.writestr("OEBPS/toc.ncx",
                   '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/"><navMap><navPoint><navLabel><text>Một</text></navLabel>'
                   '<content src="ch%201.xhtml"/><navPoint><navLabel><text>Hai</text></navLabel>'
                   '<content src="ch2.xhtml#x"/></navPoint></navPoint></navMap></ncx>')
        z.writestr("OEBPS/ch 1.xhtml", '<?xml version="1.0"?><html><head><title/></head><body><a id="q"/><p>Xin chào</p></body></html>')
        z.writestr("OEBPS/ch2.xhtml", '<html><body><p id="x">Tạm biệt &amp; hẹn gặp</p></body></html>')


class Formats(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.path = lambda n: os.path.join(self.tmp.name, n)

    def test_epub(self):
        make_epub(self.path("a.epub"))
        b = open_reflowable(self.path("a.epub"))
        self.assertEqual((b.title, b.author), ("Đạo Quân", "Dược Thiên Sầu"))
        self.assertEqual(b.chapters, ["/OEBPS/ch%201.xhtml", "/OEBPS/ch2.xhtml"])
        self.assertEqual(b.toc, [(0, "Một", "/OEBPS/ch%201.xhtml"), (1, "Hai", "/OEBPS/ch2.xhtml#x")])
        self.assertEqual(b.chapter_of("/OEBPS/ch%201.xhtml"), 0)
        data, mime = b.get("/OEBPS/ch%201.xhtml")
        self.assertEqual(mime, "text/html")
        self.assertIn(b'<title></title>', data)
        self.assertIn(b'<a id="q"></a>', data)
        self.assertIn("Tạm biệt & hẹn gặp", html_to_text(b.chapter_html(1)))

    def test_rejects_garbage(self):
        for name, data in (("a.epub", b"PK\x03\x04junk"), ("b.azw3", b"\0" * 60 + b"BOOKMOBI" + b"\0" * 60),
                           ("c.pdf", b"hello"), ("d.mobi", b"")):
            with open(self.path(name), "wb") as f:
                f.write(data)
            with self.assertRaises(BookError, msg=name):
                open_reflowable(self.path(name))

    def test_mobi6_with_filepos_and_drm(self):
        def build(name, enc=0):
            head = b"<html><body><a filepos=%010d>Hai</a>"
            one = b"<p>Mot</p><mbp:pagebreak/>"
            text = head % (len(head % 0) + len(one)) + one + b"<h1>Hai</h1></body></html>"
            r0 = struct.pack(">HHLHHHH", 1, 0, len(text), 1, 4096, enc, 0) + b"MOBI" + struct.pack(">LLL", 232, 2, 65001)
            r0 = r0.ljust(16 + 232, b"\0")
            r0 = bytearray(r0)
            struct.pack_into(">L", r0, 36, 6)
            struct.pack_into(">LL", r0, 0x54, len(r0), 4)
            struct.pack_into(">L", r0, 0xF4, mobi.NULL)
            recs = [bytes(r0) + b"Test", text]
            off, table = 78 + 16 + 2, b""
            for r in recs:
                table += struct.pack(">LL", off, 0)
                off += len(r)
            with open(self.path(name), "wb") as f:
                f.write(b"\0" * 60 + b"BOOKMOBI" + b"\0" * 8 + struct.pack(">H", 2) + table + b"\0\0" + b"".join(recs))
        build("m.mobi")
        b = open_reflowable(self.path("m.mobi"))
        self.assertEqual((b.title, len(b.chapters)), ("Test", 2))
        self.assertIn(b'href="/part/1"', b.get("/part/0")[0])
        self.assertIn(b"<h1>Hai</h1>", b.get("/part/1")[0])
        build("drm.mobi", enc=2)
        with self.assertRaisesRegex(BookError, "DRM"):
            open_reflowable(self.path("drm.mobi"))

    def test_palmdoc_native_matches_python(self):
        sample = b"\x03abc" + b"hello" + bytes([0x80 | (5 >> 5), (5 << 3 & 0xFF) | 2]) + bytes([0x80, 1 << 3 | 7]) + b"\xe1"
        self.assertEqual(mobi._palmdoc_py(sample), b"abchello" + b"hello" + b"o" * 10 + b" a")
        self.assertEqual(mobi.palmdoc(sample), mobi._palmdoc_py(sample))

    def test_huffcdic(self):
        # Every code is 8 bits; code c maps to phrase 255 - c.
        d1 = b"".join(struct.pack(">L", (255 << 8) | 0x80 | 8) for _ in range(256))
        d2 = struct.pack(">64L", *([0, 0] * 32))
        huff = b"HUFF" + struct.pack(">LLL", 24, 24, 24 + 1024) + b"\0" * 8 + d1 + d2
        words = [b"xin ", b"chao"] + [b"?"] * 254
        offs, blob = [], b""
        for w in words:
            offs.append(512 + len(blob))
            blob += struct.pack(">H", len(w) | 0x8000) + w
        cdic = b"CDIC" + struct.pack(">LLL", 16, 256, 8) + struct.pack(">256H", *offs) + blob
        self.assertEqual(mobi.HuffCdic(huff, [cdic])(bytes([255, 254, 255])), b"xin chaoxin ")

    def test_normalise_keeps_void_tags(self):
        self.assertEqual(normalise_html("<!DOCTYPE html PUBLIC 'x'>\n<p/><br/><img src='a'/>"),
                         "<!DOCTYPE html>\n<p></p><br/><img src='a'/>")


class TextAndLibrary(unittest.TestCase):
    def test_vietnamese_search(self):
        self.assertEqual(fold("Đạo Quân"), "dao quan")
        needle, key = matcher("dao quan")
        self.assertIn(needle, key("bộ ĐẠO QUÂN này"))
        needle, key = matcher("Đạo")
        self.assertIn(needle, key("ĐẠO"))
        self.assertNotIn(needle, key("dao"))

    def test_moved_file_keeps_progress_and_hide(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            os.makedirs(os.path.join(d, "covers"))
            lib = Library(d)
            old, new = os.path.join(d, "a.epub"), os.path.join(d, "sub", "a.epub")
            make_epub(old)
            self.assertEqual(sniff(old), "epub")
            i = lib.add(old, "EPUB", "a")
            lib.save_position(i, "/x#@0.5", 0.5)
            lib.add_bookmark(i, "/x", "đây", 0.5)
            os.makedirs(os.path.dirname(new))
            os.rename(old, new)
            self.assertEqual(lib.add(new, "EPUB", "a"), i)
            self.assertEqual(lib.book(i)["progress"], 0.5)
            lib.hide(i)
            lib.add(new, "EPUB", "a")
            self.assertEqual(lib.books(), [])
            lib.add(new, "EPUB", "a", unhide=True)
            self.assertEqual(len(lib.books()), 1)
            self.assertEqual(len(lib.bookmarks(i)), 1)
            lib.close()

    def test_edited_metadata(self):
        self.assertEqual([parse_date(t) for t in ("18/5/2024", "05/2024", "2024", "2024-05-18", "", "31/02/2024", "mai")],
                         ["2024-05-18", "2024-05", "2024", "2024-05-18", "", None, None])
        self.assertEqual((show_date("2024-05-18"), tidy_date("0101-01-01 00:00:00+00:00"), tidy_date("2017-08-03")),
                         ("18/05/2024", "", "2017-08-03"))
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            os.makedirs(os.path.join(d, "covers"))
            lib = Library(d)
            path = os.path.join(d, "a.epub")
            make_epub(path)
            i = lib.add(path, "EPUB", "a")
            self.assertIsNone(lib.changes(lib.book(i)))
            lib.edit_metadata(i, "Mới", "A & B", "NXB", "2024")
            lib.set_metadata(i, "Đạo Quân", "x")                       # a later scan of the file
            self.assertEqual(lib.changes(lib.book(i)), {"title": "Mới", "authors": ["A", "B"], "publisher": "NXB",
                                                        "published": "2024", "cover": None})
            lib.reset_metadata(i)
            self.assertEqual(len(lib.unscanned()), 1)
            lib.set_metadata(i, "Đạo Quân", "x")
            self.assertEqual(lib.book(i)["title"], "Đạo Quân")
            lib.close()

    def test_views_categories_and_upgrade_from_1_0(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            os.makedirs(os.path.join(d, "covers"))
            db = sqlite3.connect(os.path.join(d, "library.db"))
            db.execute("CREATE TABLE books(id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL, title TEXT NOT NULL, "
                       "author TEXT NOT NULL DEFAULT '', format TEXT NOT NULL, size INTEGER NOT NULL, mtime REAL NOT NULL, "
                       "added REAL NOT NULL, opened REAL NOT NULL DEFAULT 0, location TEXT NOT NULL DEFAULT '', "
                       "progress REAL NOT NULL DEFAULT 0, scanned INTEGER NOT NULL DEFAULT 0, "
                       "hidden INTEGER NOT NULL DEFAULT 0, missing INTEGER NOT NULL DEFAULT 0)")
            for i, fmt in enumerate(("EPUB", "PDF", "PDF"), 1):
                db.execute("INSERT INTO books(id,path,title,format,size,mtime,added,progress) VALUES(?,?,?,?,1,1,1,0.4)",
                           (i, f"/{i}", f"b{i}", fmt))
            db.commit()
            db.close()
            library.DEFAULT_FOLDER = folder = os.path.abspath("/books")
            lib = Library(d)
            self.assertEqual(lib.folders(), [folder])
            self.assertEqual(lib.book(1)["progress"], 0.4)
            cat = lib.add_category("Truyện")
            self.assertEqual(lib.add_category("Truyện"), cat)
            lib.set_category(1, cat, True)
            lib.set_category(2, cat, True)
            lib.set_favorite(2, True)
            lib.mark_opened(3)
            lib.hide(2)
            ids = lambda v: [r["id"] for r in lib.books(view=v)]  # noqa: E731
            self.assertEqual([ids(v) for v in ("recent", "favorite", "deleted", "fmt:PDF", f"cat:{cat}")],
                             [[3], [], [2], [3], [1]])
            lib.restore(2)
            counts = lib.counts()
            for v in ("all", "recent", "favorite", "fmt:EPUB", "fmt:PDF", f"cat:{cat}"):
                self.assertEqual(counts[v], len(ids(v)), v)
            other = lib.add_category("Khác")
            self.assertFalse(lib.rename_category(other, "Truyện"))
            self.assertTrue(lib.rename_category(other, "Kỹ thuật"))
            lib.remove_category(cat)
            self.assertEqual((lib.book_categories(1), len(ids("all"))), (set(), 3))
            lib.remove_folder(folder)
            lib.close()
            lib = Library(d)
            self.assertEqual(lib.folders(), [])      # stays removed
            lib.close()


class Kindle(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.docs = os.path.join(self.tmp.name, "K", "documents")
        os.makedirs(os.path.join(self.docs, "Tác giả", "x.sdr"))
        self.device = kindle.FolderKindle(os.path.dirname(self.docs))

    def write(self, *name, data=b"x"):
        path = os.path.join(self.tmp.name, *name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def test_matching(self):
        def row(stem, title, author=""):
            return {"path": f"/b/{stem}.epub", "title": title, "author": author, "edited": 0}
        index = kindle.Index([kindle.Entry("Hệ Thống_ Một.azw3"), kindle.Entry("Dune_B00B7NPRY8.kfx"),
                              kindle.Entry("B000FC1PJI.azw", "Tập 1", "Nguyễn A"),
                              kindle.Entry("Gửi qua mail_0123456789ABCDEF0123456789ABCDEF.azw3"),
                              kindle.Entry(kindle.safe_stem("dài " * 100) + ".azw3"), kindle.Entry("!!!.pdf")])
        for r in (row("He Thong - Mot", "?"), row("x", "Dune", "Frank Herbert"), row("x", "TẬP 1", "A, Nguyễn"),
                  row("gửi qua mail", "x"), row("dài " * 100, "x"), row("x", "Tập 1")):
            self.assertTrue(index.has(r), r)
        for r in (row("x", "Tập 1", "Trần B"), row("x", "Tập 2", "Nguyễn A"), row("???", "..."), row("Hệ Thống", "Hệ Thống")):
            self.assertFalse(index.has(r), r)

    def test_scan_reads_titles_and_skips_the_rest(self):
        sample = os.path.join(os.path.dirname(os.path.abspath(__file__)), "samples", "sample.azw3")
        with open(sample, "rb") as f:
            self.write("K", "documents", "Tác giả", "B00.azw3", data=f.read())
        self.write("K", "documents", "Tác giả", "x.sdr", "y.azw3")
        self.write("K", "documents", "My Clippings.txt")
        os.makedirs(os.path.join(self.docs, "dictionaries"))
        self.write("K", "documents", "dictionaries", "Oxford.azw")
        self.write("K", "documents", "hỏng.mobi", data=b"\0" * 60 + b"BOOKMOBI\xff\xff\xff\xff")
        leftover = self.write("K", "documents", ".arclibra-1.part")
        entries = sorted(self.device.scan())
        self.assertEqual([e.name for e in entries], ["B00.azw3", "hỏng.mobi"])
        book = open_reflowable(sample)
        self.assertEqual(entries[0].title, book.title)
        self.assertFalse(os.path.exists(leftover))

    def test_copy_never_overwrites_and_cleans_up(self):
        src = self.write("Sách_ hay.azw3", data=os.urandom(3 << 20))
        stop, seen = threading.Event(), []
        name = kindle.send(self.device, src, lambda verb, f: seen.append(f), stop)
        target = os.path.join(self.docs, name)
        with open(src, "rb") as a, open(target, "rb") as b:
            self.assertEqual(a.read(), b.read())
        self.assertEqual(seen[-1], 1)
        self.write("K", "documents", name, data=b"mine")
        kindle.send(self.device, src, lambda *a: None, stop)
        self.assertEqual(os.path.getsize(target), 4)
        self.write("K", "documents", name, data=b"")                  # cut off by an unplugged cable
        self.assertEqual(self.device.scan(), [])
        kindle.send(self.device, src, lambda *a: None, stop)
        self.assertEqual(os.path.getsize(target), 3 << 20)
        other = self.write("b.pdf", data=b"1" * (3 << 20))
        with self.assertRaises(kindle.Cancelled):
            kindle.send(self.device, other, lambda *a: stop.set(), stop)
        self.assertEqual(sorted(os.listdir(self.docs)), sorted([name, "Tác giả"]))
        stop.clear()
        self.device.free = lambda: 5
        with self.assertRaisesRegex(kindle.KindleError, "chỗ trống"):
            kindle.send(self.device, other, lambda *a: None, stop)

    def picture(self, *name, size=(600, 900), color=0xFF0000FF):
        pixbuf = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, *size)
        pixbuf.fill(color)
        path = os.path.join(self.tmp.name, *name)
        pixbuf.savev(path, "png", [], [])
        return path

    def test_home_screen_cover_and_edited_copy(self):
        thumbs = os.path.join(self.tmp.name, "K", "system", "thumbnails")
        os.makedirs(thumbs)
        samples, stop = os.path.join(os.path.dirname(os.path.abspath(__file__)), "samples"), threading.Event()
        cover = os.path.join(self.tmp.name, "c.jpg")
        with open(self.picture("c.png"), "rb") as f, open(cover, "wb") as out:
            out.write(pictures.jpeg(f.read(), 1600, 2400))
        changes = {"title": "Tên mới: hay", "authors": ["Lê A", "Trần B"], "publisher": "", "published": "2024-05",
                   "cover": cover}
        for name in ("sample.azw3", "sample.mobi"):
            src = os.path.join(samples, name)
            with open(src, "rb") as f:
                before = f.read()
            kindle.send(self.device, src, lambda *a: None, stop, changes)
            with open(src, "rb") as f:
                self.assertEqual(f.read(), before)                    # the original is left alone
            old, new = open_reflowable(src), open_reflowable(os.path.join(self.docs, name))
            self.assertEqual((new.title, new.author, new.publisher, new.published), ("Tên mới: hay", "Lê A, Trần B", "", "2024-05"))
            self.assertEqual([new.chapter_html(i) for i in range(len(new.chapters))],
                             [old.chapter_html(i) for i in range(len(old.chapters))])
            self.assertEqual(new.toc, old.toc)
            shown = kindle._picture_name(kindle._mobi_header(os.path.join(self.docs, name)))
            size = GdkPixbuf.Pixbuf.new_from_file(os.path.join(thumbs, shown))
            self.assertEqual((size.get_width(), size.get_height()), (333, 500))
            os.remove(os.path.join(thumbs, shown))                    # dropped by the Kindle: back at the next connection
            self.device.scan()
            self.assertTrue(os.path.getsize(os.path.join(thumbs, shown)))

    def test_detection(self):
        root = os.path.dirname(self.docs)
        self.assertTrue(kindle._is_disk_kindle(root, "Kindle"))
        self.assertFalse(kindle._is_disk_kindle(root, "USB"))        # any stick may have a documents folder
        self.assertTrue(kindle.is_mtp_kindle("Kindle Paperwhite", "mtp://x/"))
        self.assertFalse(kindle.is_mtp_kindle("Pixel", "mtp://Google_Pixel/"))

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_windows_portable_devices(self):
        found = []
        self.assertGreaterEqual(kindle._wpd().wpd_devices(kindle._WPD_NAME(found.append)), 0)
        self.assertEqual(kindle._wpd().wpd_ready("no such device"), -1)
        kindle.find([])

    @unittest.skipIf(os.name == "nt", "gvfs only")
    def test_gio_copy(self):
        """The MTP code path on a local folder: same Gio calls, other backend."""
        from gi.repository import Gio
        root = Gio.File.new_for_path(os.path.dirname(self.docs))
        device = kindle.GioKindle(root, "Kindle", None, Gio.File.new_for_path(self.docs))
        src, stop = self.write("Đạo.azw3", data=b"abc" * 99999), threading.Event()
        kindle.send(device, src, lambda *a: None, stop)
        self.assertEqual([e.name for e in device.scan()], ["Đạo.azw3"])
        self.assertGreater(device.free(), 0)
        big = self.write("Lớn.pdf", data=b"\1" * (40 << 20))
        stop.set()
        with self.assertRaises(kindle.Cancelled):
            kindle.send(device, big, lambda *a: None, stop)
        self.assertEqual([e.name for e in device.scan()], ["Đạo.azw3"])


if __name__ == "__main__":
    unittest.main()
