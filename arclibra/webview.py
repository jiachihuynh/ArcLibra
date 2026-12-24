"""EPUB / MOBI / AZW3 reader on WebKitGTK (Linux)."""
from urllib.parse import urlsplit

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("WebKit2", "4.1")
gi.require_version("Soup", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Soup, WebKit2  # noqa: E402

from .webreader import SCRIPT, THEMES, ReaderBase, stylesheet  # noqa: E402


class WebReader(Gtk.Overlay, ReaderBase):
    def __init__(self, settings):
        Gtk.Overlay.__init__(self)
        self._init_reader(settings)
        ctx = WebKit2.WebContext.new_ephemeral()
        ctx.set_cache_model(WebKit2.CacheModel.DOCUMENT_VIEWER)
        # Books must never reach the network: dead proxy on top of the CSP.
        ctx.get_website_data_manager().set_network_proxy_settings(
            WebKit2.NetworkProxyMode.CUSTOM, WebKit2.NetworkProxySettings.new("http://127.0.0.1:9", None))
        ctx.register_uri_scheme("arc", self._serve)
        ctx.connect("download-started", lambda c, d: d.cancel())
        self._content = WebKit2.UserContentManager()
        self._content.register_script_message_handler("arc")
        self._content.connect("script-message-received::arc", self._on_message)
        self._content.add_script(WebKit2.UserScript(
            SCRIPT, WebKit2.UserContentInjectedFrames.TOP_FRAME, WebKit2.UserScriptInjectionTime.START, None, None))
        self.view = WebKit2.WebView(web_context=ctx, user_content_manager=self._content)
        ws = self.view.get_settings()
        for name, value in (("enable-javascript-markup", False), ("zoom-text-only", True), ("enable-webgl", False),
                            ("enable-webaudio", False), ("enable-media", False), ("enable-page-cache", False),
                            ("enable-html5-database", False), ("enable-html5-local-storage", False),
                            ("enable-back-forward-navigation-gestures", False), ("enable-smooth-scrolling", True),
                            ("default-font-family", "Noto Serif"), ("default-charset", "utf-8")):
            if ws.find_property(name):
                ws.set_property(name, value)
        self.view.connect("decide-policy", self._on_policy)
        self.view.connect("context-menu", self._on_menu)
        self.view.connect("web-process-terminated", self._on_crash)
        self.add(self.view)
        self.apply_settings()
        self.view.load_uri("arc://warm/")      # start the web process before it is needed

    def _load(self, url):
        self.view.load_uri(url)

    def _serve(self, request):
        data, mime = self.resource(request.get_uri())
        if mime == "text/html":
            mime = "text/html; charset=utf-8"
        response = WebKit2.URISchemeResponse.new(Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(data)), len(data))
        response.set_content_type(mime)
        headers = Soup.MessageHeaders.new(Soup.MessageHeadersType.RESPONSE)
        headers.append("Content-Security-Policy", self.csp)
        response.set_http_headers(headers)
        request.finish_with_response(response)

    def _on_policy(self, view, decision, kind):
        if kind == WebKit2.PolicyDecisionType.RESPONSE:
            return False
        action = decision.get_navigation_action()
        uri = action.get_request().get_uri() or ""
        clicked = action.get_navigation_type() == WebKit2.NavigationType.LINK_CLICKED
        if kind == WebKit2.PolicyDecisionType.NAVIGATION_ACTION and uri.startswith("arc://"):
            if uri.startswith("arc://warm") or self.is_chapter(uri):
                return False
        elif clicked and uri.startswith(("http://", "https://", "mailto:")):
            Gtk.show_uri_on_window(self.get_toplevel(), uri, Gdk.CURRENT_TIME)
        decision.ignore()
        return True

    @staticmethod
    def _on_menu(view, menu, event, hit):
        keep = {WebKit2.ContextMenuAction.COPY, WebKit2.ContextMenuAction.SELECT_ALL}
        for item in list(menu.get_items()):
            if item.get_stock_action() not in keep:
                menu.remove(item)
        return menu.get_n_items() == 0

    def _on_crash(self, view, reason):
        self._crashed()

    def _js(self, code):
        self.view.evaluate_javascript(code, -1, None, None, None, None)

    def _on_message(self, manager, result):
        value = result.get_js_value() if hasattr(result, "get_js_value") else result
        self._message(value.to_string())

    def history_back(self):
        if self.view.can_go_back():
            item = self.view.get_back_forward_list().get_back_item()
            if urlsplit(item.get_uri()).netloc == f"b{self.serial}":
                self.view.go_back()

    # -- appearance --------------------------------------------------------
    def apply_settings(self):
        self._content.remove_all_style_sheets()
        self._content.add_style_sheet(WebKit2.UserStyleSheet(
            stylesheet(self.settings), WebKit2.UserContentInjectedFrames.ALL_FRAMES,
            WebKit2.UserStyleLevel.USER, None, None))
        self.view.set_zoom_level(self.settings["zoom"])
        color = Gdk.RGBA()
        color.parse(THEMES[self.settings["theme"]][0])
        self.view.set_background_color(color)
        if self._loaded_path:
            self._js("setTimeout(arc.relayout, 30)")

    def snippet(self, callback):
        def done(view, result):
            try:
                callback(view.evaluate_javascript_finish(result).to_string())
            except GLib.Error:
                callback("")
        self.view.evaluate_javascript("arc.snippet()", -1, None, None, None, done)

    def close(self):
        self._close_book()
        self.view.load_uri("arc://warm/")
