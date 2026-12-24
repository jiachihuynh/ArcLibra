"""Small outline icons drawn from path data, so they look the same under every icon theme."""
import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GdkPixbuf, Gtk  # noqa: E402

_PATHS = {
    "books": "M12 6v14M12 6c-2-1.6-5-2-9-2v14c4 0 7 .4 9 2 2-1.600 5-2 9-2V4c-4 0-7 .4-9 2M6 8.500h3M6 12h3M15 8.500h3M15 12h3",
    "recent": "M4 5v4.500h4.500M4.300 9.200a8.500 8.500 0 1 1-.6 4.300M12 7.500V12l3 2",
    "star": "M12 3l2.800 5.900 6.400.8-4.700 4.500 1.200 6.400-5.700-3.100-5.700 3.100 1.200-6.400L2.800 9.700l6.400-.8z",
    "file": "M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8zM14 3v5h5",
    "trash": "M4 6.500h16M9 6.500V4h6v2.500M6 6.500V20h12V6.500M10 10.500v6M14 10.500v6",
    "folder": "M3 19V5h6l2 2.500h8V11M3 19l3-8h16l-3 8z",
    "folder-add": "M12 19H3V5h6l2 2.500h9V12M18 14.500v7M14.500 18h7",
    "plus": "M12 4.500v15M4.500 12h15",
    "gear": "M12 8.500a3.500 3.500 0 1 0 0 7 3.500 3.500 0 0 0 0-7zM10.300 3h3.400l.5 2.600 1.900 1.100 2.500-.9 1.700 2.900-2 1.700v2.200l2 1.700"
            "-1.700 2.900-2.500-.9-1.900 1.100-.5 2.600h-3.400l-.5-2.600-1.900-1.100-2.500.9-1.700-2.900 2-1.700v-2.200l-2-1.700 1.700-2.900 2.500.9 1.900-1.100z",
    "help": "M4 4h16v13h-6l-2 3-2-3H4zM9.800 8.500c.3-1.300 1.200-1.800 2.200-1.800 1.300 0 2.200.8 2.200 1.900 0 1.500-2.200 1.700-2.200 3.200M12 14v.3",
    "kindle": "M7 3h10a1.500 1.500 0 0 1 1.500 1.500v15A1.500 1.500 0 0 1 17 21H7a1.500 1.500 0 0 1-1.500-1.500v-15A1.500 1.500 0 0 1 7 3zM8.500 6h7v10.500h-7zM11 18.800h2",
    "grid": "M4 4h6.500v6.500H4zM13.500 4H20v6.500h-6.500zM4 13.500h6.500V20H4zM13.500 13.500H20V20h-6.500z",
    "list": "M9 6h11M9 12h11M9 18h11M4 6h1M4 12h1M4 18h1",
    "back": "M15 5l-7 7 7 7",
    "font": "M4 19l6-14 6 14M6.200 14h7.600M17 19l2.500-6 2.500 6",
    "expand": "M14 4h6v6M20 4l-7 7M10 20H4v-6M4 20l7-7",
    "bookmark": "M7 4h10v16l-5-4-5 4z",
    "search": "M10.500 4a6.500 6.500 0 1 0 0 13 6.500 6.500 0 0 0 0-13zM15.300 15.300L20.500 20.500",
    "minus": "M5 12h14",
    "down": "M6 9l6 6 6-6",
    "up": "M6 15l6-6 6 6",
}


# Icon theme names used in the reader, for systems without such a theme.
THEMED = {"go-previous-symbolic": "back", "view-list-symbolic": "list", "preferences-desktop-font-symbolic": "font",
          "view-fullscreen-symbolic": "expand", "bookmark-new-symbolic": "bookmark", "edit-find-symbolic": "search",
          "zoom-in-symbolic": "plus", "zoom-out-symbolic": "minus", "edit-delete-symbolic": "trash",
          "list-remove-symbolic": "minus"}


def image(name, size=20, color="#2b2d33"):
    img = Gtk.Image()

    def draw(*_):
        f = img.get_scale_factor()
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{size * f}" height="{size * f}" viewBox="0 0 24 24">'
               f'<path d="{_PATHS[name]}" fill="none" stroke="{color}" stroke-width="1.6" stroke-linecap="round" '
               'stroke-linejoin="round"/></svg>')
        loader = GdkPixbuf.PixbufLoader.new_with_type("svg")
        loader.write(svg.encode())
        loader.close()
        img.set_from_surface(Gdk.cairo_surface_create_from_pixbuf(loader.get_pixbuf(), f, None))
    draw()
    img.connect("notify::scale-factor", draw)
    return img
