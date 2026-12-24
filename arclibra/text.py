"""Vietnamese-friendly text folding: 'dao quan' finds 'Đạo Quân'."""
import unicodedata


class _Fold(dict):
    """Lazy 1:1 character map, so folded text keeps the original offsets."""

    def __missing__(self, cp):
        ch = chr(cp)
        base = {"đ": "d", "Đ": "d"}.get(ch) or unicodedata.normalize("NFD", ch)[0].lower()
        self[cp] = base if len(base) == 1 else ch
        return self[cp]


class _Lower(dict):
    def __missing__(self, cp):
        low = chr(cp).lower()
        self[cp] = low if len(low) == 1 else chr(cp)
        return self[cp]


_FOLD, _LOWER = _Fold(), _Lower()


def fold(s):
    return unicodedata.normalize("NFC", s).translate(_FOLD)


def matcher(query):
    """Return (needle, key function). Accents only matter if the query has any."""
    q = unicodedata.normalize("NFC", query)
    if fold(q) == q.lower():
        return q.lower(), lambda s: s.translate(_FOLD)
    return q.lower(), lambda s: s.translate(_LOWER)
