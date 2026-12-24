"""Run: python3 -m unittest discover -s tests"""
import os
import sqlite3
import struct
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from arclibra.formats import BookError, html_to_text, normalise_html, open_reflowable, sniff  # noqa: E402
from arclibra.formats import mobi  # noqa: E402
from arclibra import library  # noqa: E402
from arclibra.library import Library  # noqa: E402
from arclibra.text import fold, matcher  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()
