import mimetypes
import posixpath
import re
import zipfile
from functools import cached_property
from urllib.parse import quote, unquote

from lxml import etree

from . import BookError, display_name, normalise_html

_PARSER = dict(recover=True, resolve_entities=False, no_network=True, huge_tree=True)


def _xml(data):
    root = etree.fromstring(data, etree.XMLParser(**_PARSER))
    if root is None:
        raise ValueError("empty XML")
    return root


def _local(el):
    return etree.QName(el).localname if isinstance(el.tag, str) else ""


def _iter(el, name):
    return (e for e in el.iter() if _local(e) == name)


def _text(el):
    return " ".join("".join(el.itertext()).split())


def decode_markup(data):
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    m = re.match(rb"\s*(?:\xef\xbb\xbf)?<\?xml[^>]*encoding=[\"']([\w.-]+)", data[:200])
    enc = m.group(1).decode() if m else "utf-8"
    try:
        return data.decode(enc, "replace").lstrip("\ufeff")
    except LookupError:
        return data.decode("utf-8", "replace").lstrip("\ufeff")


class EpubBook:
    def __init__(self, path):
        self.path = path
        try:
            self._zip = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError) as e:
            raise BookError("File EPUB bị hỏng hoặc chưa tải xong.") from e
        self._names = {i.filename: i for i in self._zip.infolist()}
        self._lower = None
        try:
            self._load_opf()
        except (KeyError, ValueError, StopIteration, etree.Error, zipfile.BadZipFile) as e:
            raise BookError("File EPUB thiếu hoặc sai mục lục nội dung (OPF).") from e
        if not self.chapters:
            raise BookError("File EPUB không có chương nào để đọc.")

    # -- container ---------------------------------------------------------
    def _find(self, name):
        name = posixpath.normpath(name).lstrip("/")
        if name in self._names:
            return name
        if self._lower is None:
            self._lower = {n.lower(): n for n in self._names}
        return self._lower.get(name.lower())

    def _read(self, name):
        real = self._find(name)
        if real is None:
            raise KeyError(name)
        try:
            return self._zip.read(real)
        except RuntimeError as e:  # encrypted member
            raise BookError("File EPUB này có mật khẩu/DRM, không đọc được.") from e

    def _load_opf(self):
        try:
            root = _xml(self._read("META-INF/container.xml"))
            opf_path = unquote(next(_iter(root, "rootfile")).get("full-path"))
        except (KeyError, StopIteration):
            opf_path = next(n for n in self._names if n.lower().endswith(".opf"))
        self._base = posixpath.dirname(opf_path)
        opf = _xml(self._read(opf_path))

        self._manifest = {}
        for it in _iter(opf, "item"):
            if it.get("href"):
                self._manifest[it.get("id")] = (self._join(self._base, it.get("href")),
                                                it.get("media-type") or "", it.get("properties") or "")
        self._mime = {p: m for p, m, _ in self._manifest.values()}
        titles = [_text(e) for e in _iter(opf, "title")]
        self.title = next((t for t in titles if t), "") or display_name(self.path)
        self.author = ", ".join(filter(None, (_text(e) for e in _iter(opf, "creator"))))
        self.publisher = next(filter(None, (_text(e) for e in _iter(opf, "publisher"))), "")
        self.published = next(filter(None, (_text(e) for e in _iter(opf, "date"))), "")
        self._opf_cover = next((m.get("content") for m in _iter(opf, "meta") if m.get("name") == "cover"), None)

        self.chapters, self.weights, self._index = [], [], {}
        for ref in _iter(opf, "itemref"):
            item = self._manifest.get(ref.get("idref"))
            real = item and self._find(item[0])
            if not real or real in self._index:
                continue
            self._index[real] = len(self.chapters)
            self.chapters.append("/" + quote(real))
            self.weights.append(max(1, self._names[real].file_size))
        spine = next(_iter(opf, "spine"), None)
        self._ncx_id = spine.get("toc") if spine is not None else None

    @staticmethod
    def _join(base, href):
        return posixpath.normpath(posixpath.join(base, unquote(href)))

    # -- toc ---------------------------------------------------------------
    @cached_property
    def toc(self):
        for load in (self._toc_nav, self._toc_ncx):
            try:
                entries = load()
            except (KeyError, ValueError, etree.Error):
                entries = []
            if entries:
                return entries
        return [(0, f"Phần {i + 1}", c) for i, c in enumerate(self.chapters)]

    def _target(self, base, href):
        path, _, frag = href.partition("#")
        real = self._find(self._join(base, path)) if path else None
        if real is None:
            return None
        return "/" + quote(real) + ("#" + quote(unquote(frag)) if frag else "")

    def _toc_nav(self):
        path = next((p for p, _, props in self._manifest.values() if "nav" in props.split()), None)
        if not path:
            return []
        root = _xml(self._read(path))
        navs = list(_iter(root, "nav"))
        nav = next((n for n in navs if any(k.endswith("type") and v == "toc" for k, v in n.attrib.items())),
                   navs[0] if navs else None)
        if nav is None:
            return []
        base, out = posixpath.dirname(path), []

        def walk(ol, level):
            for li in ol:
                if _local(li) != "li":
                    continue
                for ch in li:
                    kind = _local(ch)
                    if kind in ("a", "span"):
                        out.append((level, _text(ch) or "…", self._target(base, ch.get("href") or "")))
                    elif kind == "ol":
                        walk(ch, level + 1)
        for ol in nav:
            if _local(ol) == "ol":
                walk(ol, 0)
        return out

    def _toc_ncx(self):
        item = self._manifest.get(self._ncx_id) or next(
            (i for i in self._manifest.values() if i[1] == "application/x-dtbncx+xml"), None)
        if not item:
            return []
        root, base, out = _xml(self._read(item[0])), posixpath.dirname(item[0]), []

        def walk(node, level):
            for np in node:
                if _local(np) != "navPoint":
                    continue
                label = next((_text(e) for e in np if _local(e) == "navLabel"), "")
                src = next((e.get("src") for e in np if _local(e) == "content"), "") or ""
                out.append((level, label or "…", self._target(base, src)))
                walk(np, level + 1)
        for nav_map in _iter(root, "navMap"):
            walk(nav_map, 0)
        return out

    # -- content -----------------------------------------------------------
    def chapter_of(self, path):
        return self._index.get(unquote(path).lstrip("/"))

    def chapter_html(self, i):
        return decode_markup(self._read(unquote(self.chapters[i])))

    def get(self, path, query=""):
        name = unquote(path).lstrip("/")
        data = self._read(name)
        mime = self._mime.get(name) or mimetypes.guess_type(name)[0] or "application/octet-stream"
        if "html" in mime or name in self._index and "svg" not in mime:
            return normalise_html(decode_markup(data)).encode("utf-8", "replace"), "text/html"
        return data, mime

    def cover(self):
        candidates = [p for p, _, props in self._manifest.values() if "cover-image" in props.split()]
        if self._opf_cover in self._manifest:
            candidates.append(self._manifest[self._opf_cover][0])
        candidates += [p for i, (p, m, _) in self._manifest.items()
                       if m.startswith("image/") and "cover" in (i + p).lower()]
        try:
            first = self.chapter_html(0)
            m = re.search(r"<(?:img|image)\b[^>]*?(?:src|href)=[\"']([^\"']+)", first, re.I)
            if m:
                candidates.append(self._join(posixpath.dirname(unquote(self.chapters[0]).lstrip("/")), m.group(1)))
        except KeyError:
            pass
        for p in candidates:
            real = self._find(p)
            if real and not real.lower().endswith((".xhtml", ".html", ".htm")):
                return self._zip.read(real)
        return None

    def close(self):
        self._zip.close()
