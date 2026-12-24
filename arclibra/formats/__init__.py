"""Format detection and the common interface for reflowable books.

A reflowable book exposes:
    title, author            str
    chapters                 list[str]   URL paths, in reading order
    weights                  list[int]   relative chapter sizes (for progress)
    toc                      list[(level, title, target)]  (lazy)
    get(path, query)         -> (bytes, mime)
    chapter_of(path)         -> int | None
    chapter_html(i)          -> str
    cover()                  -> bytes | None
"""
import html
import os
import re

EXTENSIONS = {".epub": "EPUB", ".azw3": "AZW3", ".azw": "AZW", ".mobi": "MOBI",
              ".prc": "PRC", ".pdf": "PDF"}


class BookError(Exception):
    """Message is shown to the user."""


class PasswordRequired(BookError):
    pass


def sniff(path):
    """Return 'epub' | 'mobi' | 'pdf' from file content, not the extension."""
    try:
        with open(path, "rb") as f:
            head = f.read(1024)
    except OSError as e:
        raise BookError(f"Không mở được file: {e.strerror}") from e
    if b"%PDF-" in head:
        return "pdf"
    if head[:4] == b"PK\x03\x04":
        return "epub"
    if head[60:68] in (b"BOOKMOBI", b"TEXtREAd"):
        return "mobi"
    if head[:4] == b"TPZ3" or head[:8] == b"\xeaDRMION\xee":
        raise BookError("File Kindle này dùng định dạng Topaz/KFX có khoá, ArcLibra không đọc được.")
    raise BookError("File không đúng định dạng EPUB, AZW3, MOBI hoặc PDF.")


def open_reflowable(path, kind=None):
    kind = kind or sniff(path)
    if kind == "epub":
        from .epub import EpubBook
        return EpubBook(path)
    from .mobi import MobiBook
    return MobiBook(path)


def display_name(path):
    return os.path.splitext(os.path.basename(path))[0]


_DROP = re.compile(r"<!--.*?-->|<(script|style|head)\b.*?</\1\s*>", re.S | re.I)
_TAG = re.compile(r"<[^>]*>")


def html_to_text(markup):
    """Text exactly as the browser's concatenated text nodes would give it."""
    return html.unescape(_TAG.sub("", _DROP.sub("", markup)))


_PROLOG = re.compile(r"^\s*(?:<\?xml[^>]*\?>|<!--.*?-->|<!DOCTYPE[^>\[]*(?:\[.*?\])?[^>]*>|\s)*", re.S | re.I)
_SELF_CLOSED = re.compile(
    r"<(a|abbr|b|big|blockquote|body|center|cite|code|dd|div|dl|dt|em|font|h[1-6]|i|iframe|li|ol|p|pre|"
    r"s|script|section|small|span|strike|strong|style|sub|sup|table|tbody|td|th|title|tr|u|ul)"
    r"((?:\s[^<>]*?)?)/>", re.I)


def normalise_html(text):
    """Make XHTML safe for the tolerant HTML parser."""
    text = _PROLOG.sub("", text, count=1)
    return "<!DOCTYPE html>\n" + _SELF_CLOSED.sub(r"<\1\2></\1>", text)
