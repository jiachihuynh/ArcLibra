"""Kindle on a USB cable: find it, list its books, copy books to it. No GTK here.

Older Kindles show up as a disk. Models from 2024 on speak MTP: through gvfs on Linux (`GioKindle`),
through Windows Portable Devices on Windows (`WpdKindle`). Everything except `candidates` and
`Device.eject` may block and belongs in a worker thread. $ARCLIBRA_KINDLE names a folder to treat as a Kindle.
"""
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unicodedata
from collections import namedtuple
from functools import lru_cache

from gi.repository import Gio, GLib

from . import pictures
from .formats import BookError, open_reflowable
from .formats.mobi import NULL, Header
from .formats.mobiedit import rewrite
from .scanner import NO_WINDOW
from .text import fold

WIN = os.name == "nt"
NATIVE = {".azw3", ".azw", ".mobi", ".prc", ".pdf"}                 # readable as they are
ON_DEVICE = NATIVE | {".kfx", ".azw4", ".azw8", ".azw1", ".tpz", ".txt"}
PART = ".arclibra-"                                                # our unfinished copies
MARGIN = 20 << 20                                                   # leave the Kindle some room

SKIP_FOLDERS = (".sdr", "dictionaries")                             # side files, built-in dictionaries

Entry = namedtuple("Entry", "name title author", defaults=("", ""))


class KindleError(Exception):
    """Message is shown to the user."""


class Cancelled(Exception):
    pass


def _is_book(name):
    return (os.path.splitext(name)[1].lower() in ON_DEVICE and not name.startswith(".")
            and name.lower() != "my clippings.txt")


def _is_shelf(name):
    return not name.startswith(".") and not name.lower().endswith(SKIP_FOLDERS)


# -- matching ----------------------------------------------------------------
_ID = re.compile(r"_(?:B[0-9A-Z]{9}|[0-9A-F]{32})(?:_EBOK)?$")      # added by Amazon to the file name


@lru_cache(8192)
def key(text):
    """Letters and digits only: 'Hệ Thống: 1' and 'he thong_ 1' are the same book name."""
    return "".join(c for c in fold(text) if c.isalnum())


def safe_stem(stem, limit=200):
    """File name accepted by FAT, NTFS and MTP; `limit` in UTF-8 bytes."""
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", unicodedata.normalize("NFC", stem))
    return stem.encode()[:limit].decode("utf-8", "ignore").strip(" .") or "book"


class Index:
    """What is on the Kindle, for asking whether a library book is there."""

    def __init__(self, entries=()):
        self.names, self.titles = set(), {}
        for e in entries:
            self.add(e)

    def add(self, entry):
        self.names.add(key(_ID.sub("", os.path.splitext(entry.name)[0])))
        self.names.discard("")
        if key(entry.title):
            self.titles.setdefault(key(entry.title), []).append(entry.author)

    def has(self, row):
        """Under its present name or, when edited, the one it had before."""
        stem = os.path.splitext(os.path.basename(row["path"]))[0]
        return bool(self.names & {key(stem), key(safe_stem(stem))}) or self._has(row["title"], row["author"]) \
            or bool(row["edited"]) and self._has(row["file_title"], row["file_author"])

    def _has(self, title, author):
        if self.names & {key(title), key(title + author), key(author + title)}:
            return True
        words = _words(author)
        return any(not words or not _words(a) or words & _words(a) for a in self.titles.get(key(title), ()))


def _words(author):
    return {w for w in re.split(r"\W+", fold(author)) if len(w) > 1}


def _mobi_header(path):
    """First record of a MOBI file, or None. Plain reads: a memory map would crash if the cable is pulled."""
    try:
        with open(path, "rb") as f:
            head = f.read(94)
            if head[60:68] != b"BOOKMOBI":
                return None
            start, end = struct.unpack(">L4xL", head[78:90])
            f.seek(start)
            return Header([f.read(min(max(0, end - start), 1 << 20))], 0)
    except (OSError, struct.error, IndexError, ValueError):
        return None


def _title(h):
    return (next(filter(None, h.exth_text(503)), "") or h.title, " ".join(h.exth_text(100))) if h else ("", "")


def _picture_name(h):
    """File in system/thumbnails that the home screen shows for a book, or None."""
    if not h:
        return None
    key, kind = (next(filter(None, h.exth_text(tag)), "") for tag in (113, 501))
    return f"thumbnail_{key}_{kind}_portrait.jpg" if kind and re.fullmatch(r"[\w-]+", key) else None


# -- devices -----------------------------------------------------------------
class Device:
    can_eject = False

    def scan(self):
        """[Entry]"""

    def free(self):
        """Free bytes, or None when unknown."""

    def put(self, source, name, progress, cancel):
        """Copy `source` to documents/`name`. progress(fraction); `cancel` is a threading.Event."""

    def put_cover(self, source, name):
        """Copy the picture `source` to system/thumbnails/`name`. Failing is harmless."""

    def eject(self, done):
        """Main thread. done(error text | None)"""


class FolderKindle(Device):
    def __init__(self, root, name="Kindle", mount=None):
        self.key, self.name, self._mount = root, name or "Kindle", mount
        self.documents = os.path.join(root, "documents")
        self.can_eject = mount is not None
        self._pictures = os.path.join(root, "system", "thumbnails")
        # The Kindle drops home screen covers it does not know from the store; calibre keeps copies here too.
        self._backup = os.path.join(root, "amazon-cover-bug")

    def scan(self):
        out, covers = [], []

        def failed(e):
            if e.filename == self.documents:
                raise KindleError("Không đọc được Kindle. Thử rút cáp rồi cắm lại.") from e
        for root, dirs, files in os.walk(self.documents, onerror=failed):
            dirs[:] = [d for d in dirs if _is_shelf(d)]
            for name in files:
                path = os.path.join(root, name)
                if name.startswith(PART) and root == self.documents:
                    try:
                        os.remove(path)                    # left behind by a copy that was cut off
                    except OSError:
                        pass
                elif _is_book(name) and _size(path):
                    h = _mobi_header(path)
                    out.append(Entry(name, *_title(h)))
                    if _picture_name(h):
                        covers.append((path, _picture_name(h), h.exth_int(201) != NULL))
        if os.path.isdir(self._pictures):
            for path, name, embedded in covers:
                self._restore_cover(path, name, embedded)
        return out

    def _restore_cover(self, book, name, embedded):
        shown, kept = os.path.join(self._pictures, name), os.path.join(self._backup, name)
        try:
            if _size(kept):
                if _size(shown) != _size(kept):
                    with open(kept, "rb") as f:
                        _write(shown, f.read())
            elif embedded and not _size(shown):
                with tempfile.TemporaryDirectory(prefix="arclibra-", ignore_cleanup_errors=True) as tmp:
                    picture = os.path.join(tmp, "cover.jpg")
                    if _extract_cover(shutil.copyfile(book, os.path.join(tmp, "book")), picture):
                        self.put_cover(picture, name)
        except OSError:
            pass

    def put_cover(self, source, name):
        if not os.path.isdir(self._pictures):
            return
        with open(source, "rb") as f:
            data = f.read()
        os.makedirs(self._backup, exist_ok=True)
        for folder in (self._backup, self._pictures):
            _write(os.path.join(folder, name), data)

    def free(self):
        try:
            return shutil.disk_usage(self.documents).free
        except OSError:
            return None

    def put(self, source, name, progress, cancel):
        target = os.path.join(self.documents, name)
        if os.path.exists(target) and os.path.getsize(target):   # empty: a copy that was cut off, replaced below
            return
        part = os.path.join(self.documents, f"{PART}{os.getpid()}.part")
        try:
            size, done = os.path.getsize(source) or 1, 0
            with open(source, "rb") as src, open(part, "wb") as dst:
                while chunk := src.read(1 << 20):
                    if cancel.is_set():
                        raise Cancelled
                    dst.write(chunk)
                    done += len(chunk)
                    if not done % (8 << 20):
                        dst.flush()
                        os.fsync(dst.fileno())             # honest progress, and nothing lost when unplugged
                    progress(done / size)
                dst.flush()
                os.fsync(dst.fileno())
            os.replace(part, target)
            _settle(target)
            if os.path.getsize(target) != os.path.getsize(source):
                raise KindleError("File chép sang Kindle không đủ. Thử gửi lại.")
        except BaseException as e:
            try:
                os.remove(part)
            except OSError:
                pass
            if isinstance(e, OSError):
                raise KindleError(f"Không chép được sang Kindle: {e.strerror or e}") from e
            raise

    def eject(self, done):
        _unmount(self._mount, done)


def _size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def _write(path, data):
    with open(path, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def _extract_cover(book, target):
    """Home screen picture from a book on this computer; False when it has no cover."""
    try:
        opened = open_reflowable(book)
        data = pictures.thumbnail(opened.cover())
        opened.close()
    except (BookError, OSError):
        return False
    if data:
        with open(target, "wb") as f:
            f.write(data)
    return bool(data)


def _settle(path):
    """Return only when a renamed file is on the device. FAT keeps the size in the folder entry, and after a
    rename that entry says 0 until the file itself is flushed again: unplugged before that, the book is empty."""
    fd = os.open(path, os.O_RDWR | getattr(os, "O_BINARY", 0))
    try:
        os.fsync(fd)
        if not WIN:
            import ctypes
            if ctypes.CDLL(None, use_errno=True).syncfs(fd):
                raise OSError(ctypes.get_errno(), os.strerror(ctypes.get_errno()))
    finally:
        os.close(fd)


def _unmount(mount, done):
    ejecting = mount.can_eject()

    def finish(m, result):
        try:
            (m.eject_with_operation_finish if ejecting else m.unmount_with_operation_finish)(result)
            done(None)
        except GLib.Error as e:
            done(e.message)
    (mount.eject_with_operation if ejecting else mount.unmount_with_operation)(
        Gio.MountUnmountFlags.NONE, Gio.MountOperation(), None, finish)


class GioKindle(Device):
    """MTP Kindle mounted by gvfs."""
    can_eject = True

    def __init__(self, root, name, mount, documents):
        self.key, self.name, self._mount, self._documents = root.get_uri(), name or "Kindle", mount, documents

    def scan(self):
        out, todo = [], [self._documents]
        try:
            while todo:
                for info, child in _children(todo.pop()):
                    name = info.get_display_name()
                    if info.get_file_type() == Gio.FileType.DIRECTORY:
                        if _is_shelf(name):
                            todo.append(child)
                    elif _is_book(name):
                        out.append(Entry(name))
        except GLib.Error as e:
            raise KindleError(f"Không đọc được Kindle: {e.message}") from e
        return out

    def free(self):
        try:
            info = self._documents.query_filesystem_info("filesystem::free", None)
            return info.get_attribute_uint64("filesystem::free") or None
        except GLib.Error:
            return None

    def put(self, source, name, progress, cancel):
        target = self._documents.get_child_for_display_name(name)
        if target.query_exists(None):
            return
        stop = Gio.Cancellable()

        def step(done, total, *_):
            progress(done / total if total else 0)
            if cancel.is_set():
                stop.cancel()
        try:
            Gio.File.new_for_path(source).copy(target, Gio.FileCopyFlags.TARGET_DEFAULT_PERMS, stop, step)
        except GLib.Error as e:
            if not e.matches(Gio.io_error_quark(), Gio.IOErrorEnum.EXISTS):
                try:
                    target.delete(None)                    # ours: it was not there before
                except GLib.Error:
                    pass
            if cancel.is_set():
                raise Cancelled from e
            raise KindleError(f"Không chép được sang Kindle: {e.message}") from e

    def put_cover(self, source, name):
        folder = self._documents.get_parent().resolve_relative_path("system/thumbnails")
        try:
            if folder.query_exists(None):
                Gio.File.new_for_path(source).copy(folder.get_child_for_display_name(name), Gio.FileCopyFlags.OVERWRITE, None, None)
        except GLib.Error:
            pass

    def eject(self, done):
        _unmount(self._mount, done)


def _children(folder):
    listing = folder.enumerate_children("standard::name,standard::display-name,standard::type", 0, None)
    while (info := listing.next_file(None)) is not None:
        yield info, listing.get_child(info)
    listing.close(None)


class WpdKindle(Device):
    """MTP Kindle on Windows, through native/wpd.cpp."""

    def __init__(self, ident, name):
        self.key, self.name = ident, name

    def _call(self, fn, *args):
        code = fn(self.key, *args)
        if code == -3:
            raise Cancelled
        if code < 0:
            raise KindleError("Không trao đổi được với Kindle. Mở khoá màn hình Kindle rồi cắm lại cáp.")
        return code

    def scan(self):
        out = []

        def found(name):
            if _is_book(name):
                out.append(Entry(name))
        self._call(_wpd().wpd_list, _WPD_NAME(found))
        return out

    def free(self):
        n = _wpd().wpd_free(self.key)
        return n if n > 0 else None

    def put(self, source, name, progress, cancel):
        def step(done, total):
            progress(done / total if total else 0)
            return int(cancel.is_set())
        self._call(_wpd().wpd_send, "documents", source, name, _WPD_STEP(step))

    def put_cover(self, source, name):
        _wpd().wpd_send(self.key, "system/thumbnails", source, name, _WPD_STEP(lambda *_: 0))


if WIN:
    import ctypes as C
    _WPD_NAME = C.CFUNCTYPE(None, C.c_wchar_p)
    _WPD_STEP = C.CFUNCTYPE(C.c_int, C.c_longlong, C.c_longlong)

    @lru_cache(None)
    def _wpd():
        lib = C.CDLL(os.path.join(os.path.dirname(os.path.abspath(__file__)), "native", "wpd.dll"))
        for name, res, *args in (("wpd_devices", C.c_int, _WPD_NAME), ("wpd_list", C.c_int, C.c_wchar_p, _WPD_NAME),
                                 ("wpd_ready", C.c_int, C.c_wchar_p), ("wpd_free", C.c_longlong, C.c_wchar_p),
                                 ("wpd_send", C.c_int, C.c_wchar_p, C.c_wchar_p, C.c_wchar_p, C.c_wchar_p, _WPD_STEP)):
            fn = getattr(lib, name)
            fn.restype, fn.argtypes = res, args
        return lib


# -- detection ---------------------------------------------------------------
def candidates(monitor):
    """Main thread, Linux: [(mount, name, root)] worth probing."""
    return [(m, m.get_name(), m.get_root()) for m in monitor.get_mounts() if not m.is_shadowed()] if monitor else []


def is_mtp_kindle(name, uri):
    return uri.startswith("mtp:") and "kindle" in (name + uri).lower()


def _is_disk_kindle(root, label):
    return os.path.isdir(os.path.join(root, "documents")) and (
        "kindle" in label.lower() or os.path.isfile(os.path.join(root, "system", "version.txt")))


def find(mounts, current=None):
    """`current`: key of the Kindle in use, not opened again just to see that it is still there.
    (Device | None, locked). `locked`: a Kindle is there but does not show its files yet."""
    fake = os.environ.get("ARCLIBRA_KINDLE")
    if fake:                                               # and never a real one: tests send books
        there = os.path.isdir(os.path.join(fake, "documents"))
        return FolderKindle(fake, "Kindle thử nghiệm") if there else None, False
    if WIN:
        return _find_windows(current)
    locked = False
    for mount, name, root in mounts:
        uri, path = root.get_uri(), root.get_path()
        if uri.startswith("file:") and path:
            if _is_disk_kindle(path, name):
                return FolderKindle(path, name, mount), False
        elif is_mtp_kindle(name, uri):
            try:
                for _, storage in _children(root):
                    for info, child in _children(storage):
                        if info.get_display_name().lower() == "documents":
                            return GioKindle(root, name, mount, child), False
            except GLib.Error:
                pass
            locked = True
    return None, locked


def _find_windows(current):
    k = C.windll.kernel32
    k.SetThreadErrorMode(1, None)                          # no "insert a disk" box for empty card readers
    drives = k.GetLogicalDrives()
    for i in range(2, 26):
        root = f"{chr(65 + i)}:\\"
        if drives >> i & 1 and k.GetDriveTypeW(root) == 2:
            label = C.create_unicode_buffer(261)
            k.GetVolumeInformationW(root, label, 261, None, None, None, None, 0)
            if _is_disk_kindle(root, label.value):
                return FolderKindle(root, label.value), False
    found, locked = [], False
    try:
        _wpd().wpd_devices(_WPD_NAME(found.append))
    except OSError:                                        # Windows N without the media feature pack
        return None, False
    for line in found:
        ident, _, name = line.partition("\t")
        if "kindle" in name.lower():
            if ident == current or _wpd().wpd_ready(ident) == 1:
                return WpdKindle(ident, name), False
            locked = True
    return None, locked


# -- conversion --------------------------------------------------------------
def converter():
    """Path of calibre's ebook-convert, or None. Kindles cannot read EPUB files copied over USB."""
    found = shutil.which("ebook-convert")
    if not found and WIN:
        for var in ("ProgramFiles", "ProgramFiles(x86)"):
            path = os.path.join(os.environ.get(var, ""), "Calibre2", "ebook-convert.exe")
            if os.path.isfile(path):
                return path
    return found


def convert(source, target, progress, cancel, options=()):
    tool = converter()
    if not tool:
        raise KindleError("Kindle không đọc được EPUB qua cáp. Cài Calibre (miễn phí) để ArcLibra tự chuyển sang AZW3.")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    frozen = WIN and getattr(sys, "frozen", False)
    if frozen:                                             # calibre must not pick up our DLLs
        C.windll.kernel32.SetDllDirectoryW(None)
    try:
        proc = subprocess.Popen([tool, source, target, *options], env=env, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace")
    except OSError as e:
        raise KindleError(f"Không chạy được Calibre: {e.strerror}") from e
    finally:
        if frozen:
            C.windll.kernel32.SetDllDirectoryW(sys._MEIPASS)
    import threading
    finished = threading.Event()

    def watch():
        while not finished.wait(0.2):
            if cancel.is_set():
                proc.kill()
                return
    threading.Thread(target=watch, daemon=True).start()
    with proc:
        for line in proc.stdout:
            m = re.match(r"(\d+)% ", line)
            if m:
                progress(int(m[1]) / 100)
    finished.set()
    if cancel.is_set():
        raise Cancelled
    if proc.returncode or not os.path.isfile(target):
        raise KindleError("Calibre không chuyển được cuốn này sang AZW3.")


def send(device, path, stage, cancel, changes=None):
    """Copy one book, converting EPUB first; returns its name there. stage(verb, fraction)
    changes: edited metadata (Library.changes) for the copy; the file at `path` stays as it is."""
    stem, ext = os.path.splitext(os.path.basename(path))
    ext = ext.lower()
    if not os.path.isfile(path):
        raise KindleError("Không tìm thấy file sách.")
    with tempfile.TemporaryDirectory(prefix="arclibra-", ignore_cleanup_errors=True) as tmp:
        cover = changes and changes["cover"]
        if ext == ".epub":
            target = os.path.join(tmp, "book.azw3")
            convert(path, target, lambda f: stage("Đang chuyển sang AZW3" if f < 0.6 else "Đang tạo file AZW3, bước lâu nhất", f),
                    cancel, ["--cover", cover] if cover else ())
            path, ext = target, ".azw3"
        elif ext not in NATIVE:
            raise BookError("Kindle không đọc được định dạng này.")
        picture = picture_name = None
        if ext == ".pdf":
            stem = changes["title"] if changes else stem           # the Kindle shows the file name
        else:
            picture, picture_name = os.path.join(tmp, "cover.jpg"), _picture_name(_mobi_header(path))
            if changes or not picture_name:
                path, picture_name = _prepare(path, os.path.join(tmp, "edited" + ext), changes, picture_name)
            if cover:
                with open(cover, "rb") as f, open(picture, "wb") as out:
                    out.write(pictures.thumbnail(f.read()))
            elif not _extract_cover(path, picture):
                picture = None
        free = device.free()
        if free is not None and free < os.path.getsize(path) + MARGIN:
            raise KindleError("Kindle không đủ chỗ trống.")
        name = safe_stem(stem) + ext
        if picture and picture_name:
            try:
                device.put_cover(picture, picture_name)
            except OSError:
                pass
        device.put(path, name, lambda f: stage("Đang gửi", f), cancel)
    return name


def _prepare(source, target, changes, picture_name):
    """Copy with the edited metadata and a key for the home screen picture: (path, picture name)"""
    values = dict(changes or {})
    cover = values.pop("cover", None)
    if cover:
        with open(cover, "rb") as f:
            data = f.read()
        values.update(cover=data, thumbnail=pictures.thumbnail(data))
    try:
        rewrite(source, target, **values)
    except BookError:
        if changes:
            raise
        return source, picture_name                              # locked by DRM: send it as it is
    return target, _picture_name(_mobi_header(target))
