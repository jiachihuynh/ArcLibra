"""Copy of a MOBI/AZW3 file with other metadata. The source file is never touched.

Only record 0 (header, EXTH, title) and the cover images change; the number of records stays the same, so every
index inside the book remains valid."""
import struct
import uuid

from . import BookError
from .mobi import NULL, Header, u16, u32

TITLE, AUTHOR, PUBLISHER, DATE, KEY, KIND = 503, 100, 101, 106, 113, 501


def _records(data):
    n = u16(data, 76)
    offsets = [u32(data, 78 + 8 * i) for i in range(n)] + [len(data)]
    return [data[a:b] for a, b in zip(offsets, offsets[1:])], offsets[0]


def _header(record, fields):
    """Record 0 with the EXTH `fields` {tag: [bytes]} replaced."""
    h = Header([record], 0)
    exth = [(tag, v) for tag, values in h.exth.items() if tag not in fields for v in values]
    exth += [(tag, v) for tag, values in fields.items() for v in values if v]
    body = b"".join(struct.pack(">LL", tag, len(v) + 8) + v for tag, v in exth)
    block = b"EXTH" + struct.pack(">LL", len(body) + 12, len(exth)) + body
    block += b"\0" * (-len(block) % 4)
    title = fields[TITLE][0] if fields.get(TITLE) else record[u32(record, 0x54):][:u32(record, 0x58)]
    head = bytearray(record[:16 + h.length])
    struct.pack_into(">LL", head, 0x54, len(head) + len(block), len(title))
    struct.pack_into(">L", head, 0x80, u32(head, 0x80) | 0x40)
    out = bytes(head) + block + title + b"\0\0"
    return out + b"\0" * (-len(out) % 4 + 2048)


def rewrite(source, target, title=None, authors=None, publisher=None, published=None, cover=None, thumbnail=None):
    """None keeps what the book has, an empty value removes it. cover, thumbnail: JPEG bytes. Returns (key, kind) of the copy,
    which name its picture on the Kindle's home screen; a book without a key gets one."""
    with open(source, "rb") as f:
        data = f.read()
    try:
        records, first = _records(data)
        main = Header(records, 0)
        if main.encryption or not main.mobi:
            raise BookError("Sách có khoá hoặc quá cũ nên không sửa được thông tin.")
        starts = [0]
        boundary = main.exth_int(121)
        if main.version != 8 and boundary != NULL and 0 < boundary < len(records) and records[boundary - 1][:8] == b"BOUNDARY":
            starts.append(boundary)
        text = lambda h, tag: next(iter(h.exth_text(tag)), "")  # noqa: E731
        key, kind = text(main, KEY) or text(main, 504) or str(uuid.uuid4()), text(main, KIND) or "EBOK"
        if cover and main.first_resource != NULL:
            for tag, picture in ((201, cover), (202, thumbnail or cover)):
                at = main.exth_int(tag)
                if at != NULL and main.first_resource + at < len(records) \
                        and records[main.first_resource + at][:4] not in (b"FONT", b"RESC", b"BOUN"):
                    records[main.first_resource + at] = picture
        for i in starts:
            codec = Header(records, i).codec
            enc = lambda s: s.encode(codec, "xmlcharrefreplace")  # noqa: E731, B023
            fields = {KEY: [enc(key)], KIND: [enc(kind)]}
            for tag, values in ((TITLE, title), (AUTHOR, authors), (PUBLISHER, publisher), (DATE, published)):
                if values is not None:
                    fields[tag] = [enc(v) for v in ([values] if isinstance(values, str) else values)]
            records[i] = _header(records[i], fields)
    except (struct.error, IndexError) as e:
        raise BookError("File MOBI/AZW3 bị hỏng hoặc chưa tải xong.") from e
    table, at = bytearray(data[:first]), first
    for i, r in enumerate(records):
        struct.pack_into(">L", table, 78 + 8 * i, at)
        at += len(r)
    with open(target, "wb") as f:
        f.write(table)
        f.writelines(records)
    return key, kind
