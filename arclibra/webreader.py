"""Chapter navigation, positions and search shared by the web engines (WebKitGTK, WebView2)."""
import bisect
import json
import re
import threading
from html import escape
from pathlib import Path
from urllib.parse import quote, urlsplit

from gi.repository import GLib

from .formats import BookError, html_to_text
from .text import matcher

THEMES = {   # background, text, link
    "light": ("#ffffff", "#1c1c1e", "#1a5fb4"),
    "sepia": ("#f6efdf", "#40352a", "#8a4b14"),
    "dark": ("#22252a", "#d3d5d9", "#8ab8f0"),
    "black": ("#000000", "#b9bbbf", "#7aa7dd"),
}
SCRIPT = (Path(__file__).parent / "data" / "reader.js").read_text(encoding="utf-8")
MAX_RESULTS = 500


def stylesheet(s):
    bg, fg, link = THEMES[s["theme"]]
    width = int(s["width"])
    css = f"""
html {{ background: {bg} !important; color: {fg}; --arc-paged: {int(s['paged'])}; }}
html:not(.arc-ready) body {{ visibility: hidden !important; }}
body {{ background: transparent !important; line-height: {s['line_height']} !important; box-sizing: border-box !important;
  overflow-wrap: break-word; -webkit-text-size-adjust: none; }}
p, li, div, blockquote, dd {{ line-height: {s['line_height']} !important; }}
img, svg, video {{ max-width: 100% !important; max-height: calc(100vh - 110px) !important; object-fit: contain; }}
pre {{ white-space: pre-wrap !important; }}
a:any-link {{ color: {link}; }}
::selection {{ background: #ffc83d; color: #000; }}
"""
    if s["theme"] in ("dark", "black"):
        css += f"""body, body *:not(a):not(img):not(svg):not(svg *) {{ color: {fg} !important; background-color: transparent !important;
  border-color: currentColor; }}\na:any-link, a:any-link * {{ color: {link} !important; }}\n"""
    if s["font"]:
        family = re.sub(r'["\\<>{};]', "", s["font"])
        css += f'body, body *:not(pre):not(code) {{ font-family: "{family}" !important; }}\n'
    if s["paged"]:
        css += f"""
html {{ height: 100% !important; overflow: hidden !important; margin: 0 !important; padding: 0 !important; --n: 1; }}
@media (min-width: {width * 2 - 160}px) {{ html {{ --n: 2; }} }}
body {{ --p: max(36px, calc((100vw / var(--n) - {width}px) / 2)); margin: 0 !important; height: 100vh !important;
  width: 100vw !important; min-width: 0 !important; max-width: none !important; padding: 44px var(--p) 34px !important;
  column-count: auto !important; column-width: calc(100vw / var(--n) - 2 * var(--p) - 1px) !important; column-gap: calc(2 * var(--p)) !important;
  column-fill: auto !important; column-rule: none !important; position: static !important; float: none !important; }}
"""
    else:
        css += f"""body {{ max-width: {width}px !important; margin: 0 auto !important; padding: 44px 28px 96px !important;
  width: auto !important; height: auto !important; column-count: auto !important; }}\n"""
    return css


class ReaderBase:
    """The engine provides _load(url), _js(code), apply_settings(), snippet(callback) and history_back().

    callbacks: on_position(), on_zoom(direction), on_key(name, ctrl, alt, shift), on_error(message)
    """

    kind = "web"
    origin, source = "arc://b{}", "arc:"           # one origin per opened book; its CSP source

    def _init_reader(self, settings):
        self.settings, self.book = settings, None
        self.chapter = self.serial = 0
        self.frac = self.end = 0.0
        self.page = self.pages = 0
        self._loaded_path = None
        self._search_id = 0
        self.on_position = self.on_error = self.on_zoom = self.on_key = lambda *a: None

    # -- loading -----------------------------------------------------------
    @property
    def base(self):
        return self.origin.format(self.serial)

    @property
    def csp(self):
        return f"default-src {self.source} data: 'unsafe-inline'; script-src 'none'; connect-src 'none'; form-action 'none'"

    def open(self, book, location=""):
        self.book, self._loaded_path = book, None
        self.serial += 1
        self._search_id += 1
        self.goto(location or book.chapters[0])

    def goto(self, target):
        """target: '/chapter/path[?query][#hash]'"""
        if not self.book or not target:
            return
        parts = urlsplit(target)
        index = self.book.chapter_of(parts.path)
        if index is None:
            return self.goto(self.book.chapters[0]) if self._loaded_path is None else None
        if self._loaded_path == parts.path and not parts.query:
            self._js(f"arc.go({json.dumps('#' + parts.fragment)})")
        else:
            self.chapter, self._loaded_path = index, None
            self._load(self.base + target)
        return None

    def is_chapter(self, uri):
        parts = urlsplit(uri)
        return bool(self.book and uri.startswith(self.base + "/") and self.book.chapter_of(parts.path) is not None)

    def resource(self, uri):
        """(bytes, mime) for a request made by the page."""
        url = urlsplit(uri)
        try:
            if not self.book or not uri.startswith(self.base + "/"):
                raise KeyError(url.path)
            return self.book.get(url.path, url.query)
        except KeyError:
            return b"", "text/plain"
        except Exception as e:           # damaged chapter: tell the reader, keep the app usable
            msg = str(e) if isinstance(e, BookError) else "Chương này bị hỏng, không hiển thị được."
            return f"<!DOCTYPE html><p>{escape(msg)}</p>".encode(), "text/html"

    def _crashed(self):
        if self.book:
            location, self._loaded_path = self.location(), None
            GLib.timeout_add(300, lambda: self.goto(location) and False)

    def _message(self, text):
        msg = json.loads(text)
        if not self.book:
            return
        kind = msg["type"]
        if kind == "pos":
            index = self.book.chapter_of(msg["path"])
            if index is None or msg["host"] != f"b{self.serial}":
                return
            self.chapter, self._loaded_path = index, msg["path"]
            self.frac, self.end, self.page, self.pages = msg["frac"], msg["end"], msg["page"], msg["pages"]
            self.on_position()
        elif kind == "next":
            self.step_chapter(1)
        elif kind == "prev":
            self.step_chapter(-1, "#@end")
        elif kind == "zoom":
            self.on_zoom(msg["dir"])
        elif kind == "key":
            self.on_key(msg["key"], msg["ctrl"], msg["alt"], msg["shift"])

    # -- navigation --------------------------------------------------------
    def step_chapter(self, delta, suffix=""):
        i = self.chapter + delta
        if 0 <= i < len(self.book.chapters):
            self.goto(self.book.chapters[i] + suffix)

    def turn(self, direction):
        self._js(f"arc.turn({direction})")

    def line(self, direction):
        self._js(f"arc.line({direction})")

    @property
    def _offsets(self):
        if getattr(self, "_offsets_for", None) is not self.book:
            total, out = 0, []
            for w in self.book.weights:
                out.append(total)
                total += w
            self._offsets_cache, self._offsets_for = (out, total), self.book
        return self._offsets_cache

    @property
    def progress(self):
        starts, total = self._offsets
        return min(1.0, (starts[self.chapter] + self.end * self.book.weights[self.chapter]) / total)

    def goto_progress(self, p):
        starts, total = self._offsets
        at = min(max(p, 0.0), 1.0) * total
        i = max(0, bisect.bisect_right(starts, at) - 1)
        self.goto(f"{self.book.chapters[i]}#@{min(0.9999, (at - starts[i]) / self.book.weights[i]):.5f}")

    def location(self):
        return f"{self.book.chapters[self.chapter]}#@{self.frac:.5f}"

    def position_label(self):
        i = self.toc_index()
        title = self.toc[i][1] if i is not None else ""
        return title, f"{self.page}/{self.pages}" if self.pages else ""

    # -- toc ---------------------------------------------------------------
    @property
    def toc(self):
        return self.book.toc

    @property
    def _toc_chapters(self):
        if getattr(self, "_toc_for", None) is not self.book:
            rows = [(self.book.chapter_of(urlsplit(t).path), i) for i, (_, _, t) in enumerate(self.toc) if t]
            self._toc_cache, self._toc_for = sorted((c, i) for c, i in rows if c is not None), self.book
        return self._toc_cache

    def toc_index(self):
        """Entry for the current chapter: its first own entry, else the last one before it."""
        rows = self._toc_chapters
        k = bisect.bisect_left(rows, (self.chapter, -1))
        if k < len(rows) and rows[k][0] == self.chapter:
            return rows[k][1]
        return rows[k - 1][1] if k else None

    # -- search ------------------------------------------------------------
    def search(self, query, on_results, on_done):
        """Streams [(chapter title, snippet, start, end, target)] to on_results."""
        self._search_id += 1
        token, book = self._search_id, self.book
        needle, key = matcher(query)
        titles = {}
        for c, i in reversed(self._toc_chapters):
            titles[c] = self.toc[i][1]

        def deliver(rows):
            if token == self._search_id:
                on_results(rows)

        def run():
            found, title = 0, ""
            for i in range(len(book.chapters)):
                if token != self._search_id:
                    return
                title = titles.get(i, title)
                try:
                    text = html_to_text(book.chapter_html(i))
                except Exception:
                    continue
                hay, rows, at, k = key(text), [], -1, 0
                while found < MAX_RESULTS:
                    at = hay.find(needle, 0 if at < 0 else at + len(needle))
                    if at < 0:
                        break
                    a, b = max(0, at - 40), at + len(needle) + 60
                    rows.append((title, text[a:at], text[at:at + len(needle)], text[at + len(needle):b],
                                 f"{book.chapters[i]}#@find={k}:{quote(query)}"))
                    k += 1
                    found += 1
                if rows:
                    GLib.idle_add(deliver, rows)
                if found >= MAX_RESULTS:
                    break
            GLib.idle_add(lambda: on_done(found, found >= MAX_RESULTS) if token == self._search_id else None)
        threading.Thread(target=run, daemon=True).start()

    def cancel_search(self):
        self._search_id += 1

    def _close_book(self):
        self.cancel_search()
        self.serial += 1
        self.book, self._loaded_path = None, None
