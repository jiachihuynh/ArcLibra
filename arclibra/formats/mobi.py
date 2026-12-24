"""MOBI 6 and KF8 (AZW3) reader.

KF8 text is stored as independently compressed records with a fixed
uncompressed size, so a chapter is read by decompressing only the records it
spans. That keeps opening time independent of book size.
"""
import bisect
import ctypes
import mmap
import os
import re
import struct
import zlib
from functools import cached_property, lru_cache

from . import BookError, display_name, normalise_html

NULL = 0xFFFFFFFF
u16 = lambda d, o: struct.unpack_from(">H", d, o)[0]
u32 = lambda d, o: struct.unpack_from(">L", d, o)[0]


# -- decompression ---------------------------------------------------------
def _palmdoc_py(data):
    out, i, n = bytearray(), 0, len(data)
    while i < n:
        c = data[i]
        i += 1
        if 1 <= c <= 8:
            out += data[i:i + c]
            i += c
        elif c < 0x80:
            out.append(c)
        elif c >= 0xC0:
            out += bytes((32, c ^ 0x80))
        else:
            if i >= n:
                break
            c = (c << 8) | data[i]
            i += 1
            dist, length = (c >> 3) & 0x7FF, (c & 7) + 3
            if not 0 < dist <= len(out):
                raise ValueError("corrupt PalmDOC data")
            if dist >= length:
                start = len(out) - dist
                out += out[start:start + length]
            else:
                for _ in range(length):
                    out.append(out[-dist])
    return bytes(out)


def _load_native():
    try:
        lib = ctypes.CDLL(os.path.join(os.path.dirname(os.path.dirname(__file__)), "native",
                                       "palmdoc.dll" if os.name == "nt" else "palmdoc.so"))
    except OSError:
        return None
    fn = lib.palmdoc_decompress
    fn.argtypes = [ctypes.c_char_p, ctypes.c_long, ctypes.c_char_p, ctypes.c_long]
    fn.restype = ctypes.c_long

    def palmdoc_c(data):
        cap = max(65536, len(data) * 8)
        buf = ctypes.create_string_buffer(cap)
        n = fn(data, len(data), buf, cap)
        if n < 0:
            raise ValueError("corrupt PalmDOC data")
        return ctypes.string_at(buf, n)
    return palmdoc_c


palmdoc = _load_native() or _palmdoc_py


class HuffCdic:
    """Amazon's HUFF/CDIC compression, used by Kindle-store MOBI files."""

    def __init__(self, huff, cdics):
        if huff[:4] != b"HUFF":
            raise ValueError("bad HUFF record")
        off1, off2 = struct.unpack_from(">LL", huff, 8)

        def entry(v):
            length = v & 0x1F
            return length, v & 0x80, (((v >> 8) + 1) << (32 - length)) - 1
        self.dict1 = [entry(v) for v in struct.unpack_from(">256L", huff, off1)]
        d2 = struct.unpack_from(">64L", huff, off2)
        self.mincode = [0] + [v << (32 - n) for n, v in enumerate(d2[0::2], 1)]
        self.maxcode = [0] + [((v + 1) << (32 - n)) - 1 for n, v in enumerate(d2[1::2], 1)]
        self.phrases = []
        for c in cdics:
            if c[:4] != b"CDIC":
                raise ValueError("bad CDIC record")
            total, bits = struct.unpack_from(">LL", c, 8)
            count = min(1 << bits, total - len(self.phrases))
            for off in struct.unpack_from(f">{count}H", c, 16):
                blen = u16(c, 16 + off)
                self.phrases.append((c[18 + off:18 + off + (blen & 0x7FFF)], blen & 0x8000))

    def __call__(self, data, depth=0):
        if depth > 32:
            raise ValueError("corrupt HUFF data")
        left, data, pos, n, out = len(data) * 8, data + b"\0" * 12, 0, 32, []
        x = struct.unpack_from(">Q", data, 0)[0]
        while True:
            if n <= 0:
                pos += 4
                x = struct.unpack_from(">Q", data, pos)[0]
                n += 32
            code = (x >> n) & 0xFFFFFFFF
            length, terminal, maxcode = self.dict1[code >> 24]
            if not terminal:
                while code < self.mincode[length]:
                    length += 1
                maxcode = self.maxcode[length]
            n -= length
            left -= length
            if left < 0 or not length:
                break
            r = (maxcode - code) >> (32 - length)
            phrase, done = self.phrases[r]
            if not done:
                phrase = self(phrase, depth + 1)
                self.phrases[r] = (phrase, 1)
            out.append(phrase)
        return b"".join(out)


# -- container -------------------------------------------------------------
class PalmDB:
    def __init__(self, path):
        try:
            with open(path, "rb") as f:
                self.data = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
        except (OSError, ValueError) as e:
            raise BookError("Không mở được file.") from e
        n = u16(self.data, 76)
        self.offsets = [o for o, _ in struct.iter_unpack(">LL", self.data[78:78 + 8 * n])] + [len(self.data)]

    def __len__(self):
        return len(self.offsets) - 1

    def __getitem__(self, i):
        if not 0 <= i < len(self):
            raise IndexError(i)
        return self.data[self.offsets[i]:self.offsets[i + 1]]


class Header:
    def __init__(self, db, start):
        self.start = start
        r = self.raw = db[start]
        self.compression, self.text_length = u16(r, 0), u32(r, 4)
        self.text_records, self.record_size = u16(r, 8), u16(r, 10) or 4096
        self.encryption = u16(r, 12)
        self.mobi = r[16:20] == b"MOBI"
        self.length = u32(r, 20) if self.mobi else 0
        self.codec = "utf-8" if self.mobi and u32(r, 28) == 65001 else "cp1252"
        self.version = u32(r, 36) if self.mobi else 1
        self.first_resource = self._field(0x6C)
        self.huff, self.huff_count = self._field(0x70), self._field(0x74)
        self.extra_flags = u16(r, 0xF2) if self.length >= 0xE4 and len(r) >= 0xF4 else 0
        self.ncx = self._field(0xF4)
        self.fragments = self._field(0xF8)
        self.skeletons = self._field(0xFC)
        self.fdst = self._field(0xC0)
        self.title = ""
        self.exth = {}
        if self.mobi:
            off, length = u32(r, 0x54), u32(r, 0x58)
            self.title = r[off:off + length].decode(self.codec, "replace").strip()
            if u32(r, 0x80) & 0x40:
                self._parse_exth(16 + self.length)

    def _field(self, off):
        return u32(self.raw, off) if self.length + 16 >= off + 4 and len(self.raw) >= off + 4 else NULL

    def _parse_exth(self, p):
        r = self.raw
        if r[p:p + 4] != b"EXTH":
            return
        count, p = u32(r, p + 8), p + 12
        for _ in range(count):
            if p + 8 > len(r):
                break
            tag, size = struct.unpack_from(">LL", r, p)
            if size < 8:
                break
            self.exth.setdefault(tag, []).append(r[p + 8:p + size])
            p += size

    def exth_text(self, tag):
        return [v.decode(self.codec, "replace").strip() for v in self.exth.get(tag, [])]

    def exth_int(self, tag):
        v = self.exth.get(tag)
        return u32(v[0], 0) if v and len(v[0]) == 4 else NULL


class RawText:
    """Random access into the uncompressed text."""

    def __init__(self, db, hdr):
        self._db, self._hdr = db, hdr
        self._starts = None   # only when records turn out not to be fixed-size
        if hdr.compression == 1:
            self._unpack = bytes
        elif hdr.compression == 2:
            self._unpack = palmdoc
        elif hdr.compression == 17480:
            recs = [db[hdr.start + hdr.huff + i] for i in range(hdr.huff_count)]
            self._unpack = HuffCdic(recs[0], recs[1:])
        else:
            raise BookError("Kiểu nén của file MOBI không được hỗ trợ.")
        self._record = lru_cache(maxsize=256)(self._read_record)

    def _read_record(self, i):
        data = self._db[self._hdr.start + 1 + i]
        flags = self._hdr.extra_flags
        for _ in range(bin(flags >> 1).count("1")):
            size = shift = 0
            for b in data[:-5:-1]:
                size |= (b & 0x7F) << shift
                shift += 7
                if b & 0x80:
                    break
            data = data[:len(data) - size] if size else data
        if flags & 1 and data:
            data = data[:-((data[-1] & 3) + 1)]
        return self._unpack(data)

    def slice(self, start, end):
        if start >= end:
            return b""
        n, size = self._hdr.text_records, self._hdr.record_size
        if self._starts is None:
            first, last = start // size, min((end - 1) // size, n - 1)
            parts = [self._record(i) for i in range(first, last + 1)]
            if all(len(p) == size for p in parts[:-1]) and (last == n - 1 or not parts or len(parts[-1]) == size):
                # a short record *before* `first` would shift us; check once, cheaply
                return b"".join(parts)[start - first * size:end - first * size]
            pos, self._starts = 0, []
            for i in range(n):
                self._starts.append(pos)
                pos += len(self._record(i))
        i = max(0, bisect.bisect_right(self._starts, start) - 1)
        out, base = [], self._starts[i]
        while i < n and self._starts[i] < end:
            out.append(self._record(i))
            i += 1
        return b"".join(out)[start - base:end - base]

    def all(self):
        return b"".join(self._read_record(i) for i in range(self._hdr.text_records))


# -- INDX tables -----------------------------------------------------------
def _varint(d, p):
    v = 0
    while p < len(d):
        b = d[p]
        p += 1
        v = (v << 7) | (b & 0x7F)
        if b & 0x80:
            break
    return v, p


def read_index(db, rec):
    """Return ([(name, {tag: [values]})], ctoc) for the INDX chain at `rec`."""
    head = db[rec]
    if head[:4] != b"INDX":
        return [], {}
    count, nctoc, tagx = u32(head, 24), u32(head, 52), u32(head, 4)
    if head[tagx:tagx + 4] != b"TAGX":
        return [], {}
    first, control_bytes = struct.unpack_from(">LL", head, tagx + 4)
    tags = [tuple(head[p:p + 4]) for p in range(tagx + 12, tagx + first, 4)]
    ctoc = {}
    for i in range(nctoc):
        d, p = db[rec + 1 + count + i], 0
        while p < len(d) and d[p]:
            size, q = _varint(d, p)
            ctoc[i * 0x10000 + p] = d[q:q + size]
            p = q + size
    entries = []
    for i in range(1, count + 1):
        d = db[rec + i]
        idxt, n = u32(d, 20), u32(d, 24)
        pos = list(struct.unpack_from(f">{n}H", d, idxt + 4)) + [idxt]
        for a, end in zip(pos, pos[1:]):
            size = d[a]
            entries.append((d[a + 1:a + 1 + size], _tag_map(d, a + 1 + size, end, tags, control_bytes)))
    return entries, ctoc


def _tag_map(d, p, end, tags, control_bytes):
    ctl, p, pending = p, p + control_bytes, []
    for tag, per_entry, mask, eof in tags:
        if eof == 1:
            ctl += 1
            continue
        v = d[ctl] & mask
        if not v:
            continue
        if v == mask and bin(mask).count("1") > 1:
            nbytes, p = _varint(d, p)
            pending.append((tag, None, nbytes))
        else:
            while not mask & 1:
                mask >>= 1
                v >>= 1
            pending.append((tag, v * per_entry, None))
    out = {}
    for tag, count, nbytes in pending:
        vals = []
        if count is not None:
            for _ in range(count):
                v, p = _varint(d, p)
                vals.append(v)
        else:
            stop = min(p + nbytes, end)
            while p < stop:
                v, p = _varint(d, p)
                vals.append(v)
        out[tag] = vals
    return out


# -- book ------------------------------------------------------------------
_IMAGE_MAGIC = ((b"\xff\xd8", "image/jpeg"), (b"\x89PNG", "image/png"), (b"GIF8", "image/gif"),
                (b"BM", "image/bmp"), (b"RIFF", "image/webp"))
_KINDLE = re.compile(rb"kindle:(flow|embed):([0-9A-V]+)(?:\?mime=([\w/+.-]+))?", re.I)
_KPOS = re.compile(rb"kindle:pos:fid:([0-9A-V]+):off:([0-9A-V]+)", re.I)


class MobiBook:
    def __init__(self, path):
        self.path, self._fonts = path, {}
        try:
            self._open(path)
        except BookError:
            raise
        except (struct.error, IndexError, ValueError, KeyError) as e:
            raise BookError("File MOBI/AZW3 bị hỏng hoặc chưa tải xong.") from e
        if not self.chapters:
            raise BookError("File không có nội dung để đọc.")

    def _open(self, path):
        db = self._db = PalmDB(path)
        hdr = main = Header(db, 0)
        boundary = hdr.exth_int(121)
        if hdr.version != 8 and boundary not in (NULL, 0) and boundary < len(db) \
                and db[boundary - 1][:8] == b"BOUNDARY":
            hdr = Header(db, boundary)     # joint file: prefer the KF8 half
        if hdr.encryption:
            raise BookError("Sách này có khoá DRM của Amazon nên ArcLibra không mở được.")
        self._hdr = hdr
        # Joint files keep all resources in the MOBI 6 half.
        self._res_base = (main if hdr is not main else hdr).first_resource
        self._raw = RawText(db, hdr)
        self.title = next(filter(None, hdr.exth_text(503)), "") or hdr.title or display_name(path)
        self.author = ", ".join(filter(None, hdr.exth_text(100)))
        self.publisher = next(filter(None, hdr.exth_text(101)), "")
        self.published = next(filter(None, hdr.exth_text(106)), "")
        self.kf8 = hdr.version == 8
        if self.kf8:
            self._open_kf8()
        else:
            self._open_mobi6()
        self.chapters = [f"/part/{i}" for i in range(len(self._parts))]

    # KF8 ------------------------------------------------------------------
    def _open_kf8(self):
        db, h = self._db, self._hdr
        self._flows = [(0, h.text_length)]
        if h.fdst not in (NULL, 0):
            rec = db[h.start + h.fdst]
            if rec[:4] == b"FDST":
                n = u32(rec, 8)
                self._flows = [struct.unpack_from(">LL", rec, 12 + 8 * i) for i in range(n)]
        self._frags, self._parts = [], []      # parts: (start, skel_end, frag_from, frag_to, end)
        frag_rows = read_index(db, h.start + h.fragments)[0] if h.fragments != NULL else []
        for name, t in frag_rows:
            self._frags.append((int(name), t[6][1]))
        f = 0
        skels = read_index(db, h.start + h.skeletons)[0] if h.skeletons != NULL else []
        for _, t in skels:
            count, start, length = t[1][0], t[6][0], t[6][1]
            end = start + length + sum(x[1] for x in self._frags[f:f + count])
            self._parts.append((start, start + length, f, f + count, end))
            f += count
        if not self._parts:
            self._parts = [(0, self._flows[0][1], 0, 0, self._flows[0][1])]
        self._starts = [p[0] for p in self._parts]
        self.weights = [max(1, p[4] - p[0]) for p in self._parts]

    def _kf8_part(self, i):
        start, skel_end, f0, f1, end = self._parts[i]
        blob = self._raw.slice(start, end)
        page, p = bytearray(blob[:skel_end - start]), skel_end - start
        for insert, length in self._frags[f0:f1]:
            at = insert - start
            page[at:at] = blob[p:p + length]
            p += length
        return bytes(page)

    # MOBI 6 ---------------------------------------------------------------
    def _open_mobi6(self):
        self._text = self._raw.all()
        cuts = [0] + [m.end() for m in re.finditer(rb"<mbp:pagebreak[^>]*>(?:\s*</mbp:pagebreak>)?", self._text, re.I)]
        cuts.append(len(self._text))
        self._parts = []
        for a, b in zip(cuts, cuts[1:]):
            while b - a > 400_000:             # keep giant chapters snappy
                m = re.compile(rb"<(?:h[1-6]|p|div)\b", re.I).search(self._text, a + 200_000, b)
                if not m:
                    break
                self._parts.append((a, m.start()))
                a = m.start()
            if re.sub(rb"<(?!img)[^>]*>|\s|&nbsp;", b"", self._text[a:b][:20000]):
                self._parts.append((a, b))
        self._starts = [p[0] for p in self._parts]
        self.weights = [max(1, b - a) for a, b in self._parts]

    # shared ---------------------------------------------------------------
    def _part_at(self, pos):
        return max(0, bisect.bisect_right(self._starts, pos) - 1)

    def _pos_target(self, pos):
        i = self._part_at(pos)
        off = max(0, pos - self._starts[i])
        return f"/part/{i}?pos={off}#arcpos" if off else f"/part/{i}"

    def _fid_target(self, fid, off):
        if fid >= len(self._frags):
            return "/part/0"
        return self._pos_target(self._frags[fid][0] + off)

    @cached_property
    def toc(self):
        try:
            entries = self._toc_ncx()
        except (struct.error, IndexError, ValueError, KeyError):
            entries = []
        return entries or [(0, f"Phần {i + 1}", c) for i, c in enumerate(self.chapters)]

    def _toc_ncx(self):
        h = self._hdr
        if h.ncx in (NULL, 0):
            return []
        rows, ctoc = read_index(self._db, h.start + h.ncx)
        items, children = [], {}
        for i, (_, t) in enumerate(rows):
            label = ctoc.get(t.get(3, [-1])[0], b"").decode(h.codec, "replace").strip()
            if self.kf8 and 6 in t:
                target = self._fid_target(*t[6][:2])
            else:
                target = self._pos_target(t.get(1, [0])[0])
            items.append((t.get(4, [0])[0], label or "…", target))
            children.setdefault(t[21][0] if 21 in t else -1, []).append(i)
        # Rows are stored breadth-first; walk the parent links to get reading order.
        out, stack = [], list(reversed(children.get(-1, [])))
        while stack and len(out) <= len(items):
            i = stack.pop()
            out.append(items[i])
            stack.extend(reversed(children.get(i, [])))
        return out if len(out) == len(items) else items

    def chapter_of(self, path):
        m = re.fullmatch(r"/part/(\d+)", path)
        return int(m.group(1)) if m and int(m.group(1)) < len(self._parts) else None

    def _part_bytes(self, i):
        if self.kf8:
            return self._kf8_part(i)
        a, b = self._parts[i]
        return self._text[a:b]

    def chapter_html(self, i):
        return self._part_bytes(i).decode(self._hdr.codec, "replace")

    def _rewrite(self, data):
        def repl(m):
            kind = b"flow" if m.group(1).lower() == b"flow" else b"res"
            return b"/%s/%d" % (kind, int(m.group(2), 32))
        data = _KINDLE.sub(repl, data)
        return _KPOS.sub(lambda m: self._fid_target(int(m.group(1), 32), int(m.group(2), 32)).encode(), data)

    def _mobi6_markup(self, data):
        data = re.sub(rb"<mbp:[^>]*>|</mbp:[^>]*>|</?(?:html|body|guide|reference)\b[^>]*>|<head>.*?</head>",
                      b"", data, flags=re.I | re.S)
        data = re.sub(rb"<a\b([^>]*?)\bfilepos=[\"']?(\d+)[\"']?",
                      lambda m: b'<a%shref="%s"' % (m.group(1), self._pos_target(int(m.group(2))).encode()),
                      data, flags=re.I)
        data = re.sub(rb"\b(?:hi|lo)?recindex=[\"']?(\d+)[\"']?",
                      lambda m: b'src="/res/%d"' % int(m.group(1)), data, flags=re.I)

        def para(m):
            attrs, css = m.group(2), b""
            for name, prop in ((b"width", b"text-indent"), (b"height", b"margin-top")):
                a = re.search(rb"\b" + name + rb"=[\"']?(-?[\d.]+)(em|pt|px|%)?", attrs, re.I)
                if a:
                    css += prop + b":" + a.group(1) + (a.group(2) or b"px") + b";"
            return b"<%s%s style=\"%s\">" % (m.group(1), attrs, css) if css else m.group(0)
        return re.sub(rb"<(p|div|blockquote)\b([^>]*)>", para, data, flags=re.I)

    def get(self, path, query=""):
        kind, _, num = path.strip("/").partition("/")
        if not num.isdigit():
            raise KeyError(path)
        n = int(num)
        if kind == "part":
            data = self._part_bytes(n)
            m = re.search(r"pos=(\d+)", query or "")
            if m:                               # drop an anchor at the exact byte offset
                at = min(int(m.group(1)), len(data))
                lt, gt = data.rfind(b"<", 0, at), data.rfind(b">", 0, at)
                at = lt if lt > gt else at
                while at < len(data) and data[at] & 0xC0 == 0x80:
                    at += 1
                body = re.search(rb"<body[^>]*>", data, re.I)
                at = max(at, body.end() if body else 0)
                data = data[:at] + b'<a id="arcpos"></a>' + data[at:]
            data = self._rewrite(data) if self.kf8 else self._mobi6_markup(data)
            return normalise_html(data.decode(self._hdr.codec, "replace")).encode("utf-8"), "text/html"
        if kind == "flow" and self.kf8:
            data = self._rewrite(self._raw.slice(*self._flows[n]))
            return data, "image/svg+xml" if b"<svg" in data[:1000] else "text/css"
        if kind == "res":
            return self._resource(n - 1)
        raise KeyError(path)

    def _resource(self, n):
        if n in self._fonts:
            return self._fonts[n], "font/otf"
        if self._res_base == NULL or n < 0:
            raise KeyError(n)
        data = self._db[self._res_base + n]
        if data[:4] == b"FONT":
            self._fonts[n] = self._font(data)
            return self._fonts[n], "font/otf"
        for magic, mime in _IMAGE_MAGIC:
            if data.startswith(magic):
                return data, mime
        return data, "application/octet-stream"

    @staticmethod
    def _font(d):
        _, flags, start, xlen, xstart = struct.unpack_from(">LLLLL", d, 4)
        body = bytearray(d[start:])
        if flags & 2 and xlen:
            key = d[xstart:xstart + xlen]
            for i in range(min(1040, len(body))):
                body[i] ^= key[i % xlen]
        return zlib.decompress(bytes(body)) if flags & 1 else bytes(body)

    def cover(self):
        for tag in (201, 202):
            off = self._hdr.exth_int(tag)
            if off != NULL:
                try:
                    data, mime = self._resource(off)
                except (KeyError, IndexError):
                    continue
                if mime.startswith("image/"):
                    return data
        return None

    def close(self):
        pass    # the mmap is released with the object; a search thread may still hold it
