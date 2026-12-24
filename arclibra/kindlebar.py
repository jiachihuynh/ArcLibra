"""Connected Kindle: status bar under the shelf, choosing and sending books."""
import os
import threading

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gio, GLib, Gtk, Pango  # noqa: E402

from . import kindle  # noqa: E402
from .formats import BookError  # noqa: E402
from .icons import image  # noqa: E402


def size_text(n):
    return f"{n / 1e9:.1f} GB".replace(".", ",") if n >= 1e9 else f"{n / 1e6:.0f} MB"


class KindleBar(Gtk.Revealer):
    """callbacks: on_change() when the set of books on the Kindle changed, on_message(text)"""

    def __init__(self, library):
        super().__init__(transition_type=Gtk.RevealerTransitionType.NONE)
        self.lib, self.device, self.index = library, None, kindle.Index()
        self.on_change = self.on_message = lambda *a: None
        self.sending = False
        self._monitor = self._thread = None
        self._total, self._free = 0, None
        self._again = self._stale = self._ejecting = False
        self._timer, self._error = 0, None
        self._cancel = threading.Event()

        box = Gtk.Box(spacing=12)
        box.get_style_context().add_class("al-kindle")
        box.pack_start(image("kindle", 22, "#1f4fe0"), False, False, 0)
        self.label = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END)
        box.pack_start(self.label, True, True, 0)
        self.spinner = Gtk.Spinner(no_show_all=True)
        box.pack_start(self.spinner, False, False, 0)
        self.progress = Gtk.ProgressBar(valign=Gtk.Align.CENTER, no_show_all=True)
        self.progress.set_size_request(150, -1)
        box.pack_start(self.progress, False, False, 0)
        self.stop_button = Gtk.Button(label="Dừng", no_show_all=True, can_focus=False)
        self.stop_button.connect("clicked", lambda *_: self.cancel())
        box.pack_start(self.stop_button, False, False, 0)
        self.eject_button = Gtk.Button(label="Ngắt kết nối", no_show_all=True, can_focus=False,
                                       tooltip_text="Ngắt an toàn trước khi rút cáp")
        self.eject_button.connect("clicked", lambda *_: self.eject())
        box.pack_start(self.eject_button, False, False, 0)
        self.add(box)

    # -- connection ----------------------------------------------------------
    def start(self):
        """Watch for a Kindle from now on."""
        if not kindle.WIN:
            self._monitor = m = Gio.VolumeMonitor.get()
            m.connect("mount-added", self._mount_changed)
            m.connect("mount-removed", self._mount_changed)
            m.connect("volume-added", lambda _, v: self._mount(v))
            for v in m.get_volumes():
                self._mount(v)
        if kindle.WIN or os.environ.get("ARCLIBRA_KINDLE"):
            GLib.timeout_add(2500, lambda: self.check() or True)
        self.check()

    def _mount(self, volume):
        """Kindles that the desktop did not mount by itself."""
        root = volume.get_activation_root()
        name = volume.get_name() or ""
        if volume.get_mount() or not (kindle.is_mtp_kindle(name, root.get_uri()) if root else "kindle" in name.lower()):
            return

        def mounted(v, result):
            try:
                v.mount_finish(result)
            except GLib.Error:                   # the desktop was faster, or the Kindle is locked
                pass
            self.check_soon()
        volume.mount(Gio.MountMountFlags.NONE, Gio.MountOperation(), None, mounted)

    def _mount_changed(self, _, mount):
        root = mount.get_root()
        if self.device and self.device.key in (root.get_uri(), root.get_path()):
            self._stale = True                   # unplugged, maybe already plugged in again
        self.check_soon()

    def check_soon(self, delay=500):
        if not self._timer:
            def go():
                self._timer = 0
                self.check()
                return False
            self._timer = GLib.timeout_add(delay, go)

    def _run(self, work):
        """The Kindle takes one job at a time."""
        self._thread = threading.Thread(target=work, daemon=True)
        self._thread.start()

    def check(self):
        if self._thread:
            self._again = True
            return
        mounts, current, stale = kindle.candidates(self._monitor), self.device, self._stale
        self._stale = False

        def work():
            entries = error = free = None
            try:
                device, locked = kindle.find(mounts, current.key if current else None)
                if device and current and device.key == current.key and not stale:
                    GLib.idle_add(self._checked, current, locked, None, None, None)
                    return
                if device:
                    GLib.idle_add(self._scanning, device.name)
                    entries, free = device.scan(), device.free()
            except (kindle.KindleError, OSError) as e:
                device, locked, error = None, False, str(e)
            GLib.idle_add(self._checked, device, locked, entries, free, error)
        self._run(work)

    def _scanning(self, name):
        self._show(f"Đang quét sách trong {name}…", spin=True)
        return False

    def _checked(self, device, locked, entries, free, error):
        self._thread = None
        had = self.device
        if entries is not None:
            self.device, self.index = device, kindle.Index(entries)
            self._total, self._free = len(entries), free
        elif device is None:
            self.device, self.index = None, kindle.Index()
        if self.device:
            self._idle()
        elif locked:
            self._show("Đã thấy Kindle nhưng chưa đọc được. Mở khoá màn hình Kindle để tiếp tục.")
            self.check_soon(3000)
        else:
            self.set_reveal_child(False)
            if had and not self._ejecting:
                self.on_message("Đã ngắt kết nối Kindle.")
        if error and error != self._error:       # Windows asks again every few seconds
            self.on_message(error)
        self._error = error
        if entries is not None or had is not self.device:
            self._ejecting = False
            self.on_change()
        self._next()
        return False

    def _next(self):
        if self._again:
            self._again = False
            self.check_soon(100)

    def eject(self):
        if self._thread or not self.device:
            return

        def done(error):
            if error:
                self._ejecting = False
                self.on_message(f"Chưa ngắt được Kindle: {error}")
            else:
                self.on_message("Rút cáp Kindle được rồi.")
        self._ejecting = True
        self.device.eject(done)

    # -- status --------------------------------------------------------------
    def _show(self, text, spin=False, fraction=None):
        self.label.set_text(text)
        self.spinner.set_visible(spin)
        self.spinner.set_property("active", spin)
        self.progress.set_visible(fraction is not None)
        self.progress.set_fraction(fraction or 0)
        self.stop_button.set_visible(self.sending)
        self.eject_button.set_visible(bool(self.device and self.device.can_eject and not spin and not self.sending))
        self.set_reveal_child(True)

    def _idle(self):
        text = f"{self.device.name}: {self._total} sách"
        if self._free:
            text += f", còn trống {size_text(self._free)}"
        self._show(text)

    # -- sending -------------------------------------------------------------
    def has(self, row):
        return self.device is not None and self.index.has(row)

    def ready(self):
        """True when books can be sent; explains why not otherwise."""
        if self.sending:
            self.on_message("Đang gửi sách, chờ xong rồi gửi tiếp.")
        elif self._thread and not self.device:
            self.on_message("Đang quét Kindle, chờ một chút.")
        elif not self.device:
            self.on_message("Chưa thấy Kindle. Cắm Kindle vào máy bằng cáp USB và mở khoá màn hình.")
        else:
            return True
        return False

    def choose(self, parent):
        """Dialog with every library book that is not on the Kindle."""
        if not self.ready():
            return
        rows = [r for r in self.lib.books(sort=self.lib.settings["sort"]) if not self.has(r)]
        if not rows:
            self.on_message("Mọi sách trong thư viện đều đã có trong Kindle.")
            return
        can_convert = bool(kindle.converter())
        store = Gtk.ListStore(bool, str, str, int, bool)
        for r in rows:
            store.append([False, " - ".join(filter(None, (r["title"], r["author"]))), r["format"], r["id"],
                          can_convert or not r["path"].lower().endswith(".epub")])
        dlg = Gtk.Dialog(title="Gửi sang Kindle", transient_for=parent, modal=True, default_width=620, default_height=520)
        dlg.add_button("Huỷ", Gtk.ResponseType.CANCEL)
        go = dlg.add_button("Gửi", Gtk.ResponseType.OK)
        go.get_style_context().add_class("suggested-action")
        area = dlg.get_content_area()
        area.set_properties(margin=14, spacing=10)
        area.pack_start(Gtk.Label(label=f"{len(rows)} cuốn chưa có trong {self.device.name}:", xalign=0), False, False, 0)
        view = Gtk.TreeView(model=store, headers_visible=False, search_column=1, activate_on_single_click=True)
        toggle = Gtk.CellRendererToggle(xpad=6, ypad=7)
        view.append_column(Gtk.TreeViewColumn("", toggle, active=0, activatable=4, sensitive=4))
        name = Gtk.TreeViewColumn("", Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END), text=1, sensitive=4)
        name.set_expand(True)
        view.append_column(name)
        view.append_column(Gtk.TreeViewColumn("", Gtk.CellRendererText(xpad=8), text=2, sensitive=4))
        scroll = Gtk.ScrolledWindow(shadow_type=Gtk.ShadowType.IN, hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroll.add(view)
        area.pack_start(scroll, True, True, 0)
        every = Gtk.CheckButton(label="Chọn tất cả")
        area.pack_start(every, False, False, 0)
        if any(r["path"].lower().endswith(".epub") for r in rows):
            area.pack_start(Gtk.Label(
                label="EPUB được chuyển sang AZW3 bằng Calibre trước khi gửi, truyện rất dài có thể mất hơn 5 phút." if can_convert
                else "Kindle không đọc được EPUB qua cáp. Cài Calibre (miễn phí) rồi mở lại hộp này để gửi được EPUB.",
                xalign=0, wrap=True, max_width_chars=70), False, False, 0)

        def count():
            n = sum(r[0] for r in store)
            go.set_sensitive(n > 0)
            go.set_label(f"Gửi {n} cuốn" if n else "Gửi")

        def flip(_, path, *a):
            if store[path][4]:
                store[path][0] = not store[path][0]
                count()

        def flip_all(b):
            for r in store:
                r[0] = b.get_active() and r[4]
            count()
        view.connect("row-activated", flip)
        every.connect("toggled", flip_all)
        count()
        dlg.show_all()
        ok = dlg.run() == Gtk.ResponseType.OK
        ids = [r[3] for r in store if r[0]]
        dlg.destroy()
        if ok:
            self.send(ids)

    def send(self, ids):
        if not ids or not self.ready():
            return
        if self._thread:                         # a check is running: it ends within moments
            GLib.timeout_add(200, lambda: self.send(ids) and False)
            return
        jobs = [(r["path"], r["title"], self.lib.changes(r)) for r in map(self.lib.book, ids)]
        device, cancel = self.device, self._cancel
        cancel.clear()
        self.sending = True
        self._show("Đang chuẩn bị gửi…", fraction=0)

        def work():
            sent, failed = 0, []
            shown = [None]
            for i, (path, title, changes) in enumerate(jobs, 1):
                def stage(verb, fraction):
                    now = (i, verb, int(fraction * 100))
                    if now != shown[0]:
                        shown[0] = now
                        where = f" {i}/{len(jobs)}" if len(jobs) > 1 else ""
                        GLib.idle_add(self._step, f"{verb}{where}: {title}", fraction)
                try:
                    stage("Đang gửi", 0)
                    name = kindle.send(device, path, stage, cancel, changes)
                    sent += 1
                    GLib.idle_add(self._sent, kindle.Entry(name))
                except kindle.Cancelled:
                    break
                except (kindle.KindleError, BookError, OSError) as e:
                    failed.append(f"{title}: {e}")
                if cancel.is_set():
                    break
            GLib.idle_add(self._done, device, sent, failed, device.free())
        self._run(work)

    def _step(self, text, fraction):
        if self.sending:
            self._show(text, fraction=fraction)
        return False

    def _sent(self, entry):
        self.index.add(entry)
        self._total += 1
        self.on_change()
        return False

    def _done(self, device, sent, failed, free):
        self._thread, self.sending, self._free = None, False, free
        if self.device:
            self._idle()
        text = f"Đã gửi {sent} cuốn sang {device.name}." if sent or not failed else ""
        if sent and device.can_eject:
            text += " Bấm Ngắt kết nối trước khi rút cáp."
        if self._cancel.is_set():
            text = f"Đã dừng. {text}"
        if failed:
            text += f"\nKhông gửi được {len(failed)} cuốn. " + failed[0]
        self.on_message(text.strip())
        self._next()
        return False

    def cancel(self):
        self._cancel.set()

    def shutdown(self):
        """Stop sending and let the unfinished copy be removed."""
        if self.sending:
            self._cancel.set()
            self._thread.join(5)
