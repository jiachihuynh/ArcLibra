"""Cover pictures: decoding, scaling and saving. Safe to use from worker threads."""
import gi

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, GLib  # noqa: E402

GRID = 320                      # width of the covers in the library
THUMBNAIL = (377, 500)          # largest cover on the Kindle's home screen


def fit(data, width, height):
    """Pixbuf of at most width x height, never enlarged; None when the data is not a picture."""
    try:
        loader = GdkPixbuf.PixbufLoader()
        loader.connect("size-prepared", lambda l, w, h: l.set_size(
            *(max(1, round(n * min(1, width / w, height / h))) for n in (w, h))))
        loader.write(data)
        loader.close()
        return loader.get_pixbuf()
    except GLib.Error:
        return None


def jpeg(data, width, height):
    """JPEG bytes on white, or None."""
    pixbuf = data and fit(data, width, height)
    if not pixbuf:
        return None
    if pixbuf.get_has_alpha():
        pixbuf = pixbuf.composite_color_simple(pixbuf.get_width(), pixbuf.get_height(), GdkPixbuf.InterpType.NEAREST,
                                               255, 8, 0xFFFFFF, 0xFFFFFF)
    return bytes(pixbuf.save_to_bufferv("jpeg", ["quality"], ["90"])[1])


def thumbnail(data):
    return jpeg(data, *THUMBNAIL)
