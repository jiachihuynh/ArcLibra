"""Import work that must not block or crash the UI.

`walk` runs in a thread; metadata and covers are extracted by a child process
(`python -m arclibra.scanner`), one JSON line in and out per book, so a broken
file can at worst kill the child.
"""
import json
import os
import subprocess
import sys
import threading

from .formats import EXTENSIONS, BookError, open_reflowable, sniff

COVER_WIDTH = 320
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def walk(folders):
    """[(path, size, mtime)] of every ebook below `folders`."""
    out = {}
    for folder in folders:
        for root, dirs, files in os.walk(folder):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for name in files:
                if os.path.splitext(name)[1].lower() in EXTENSIONS and not name.startswith("."):
                    path = os.path.join(root, name)
                    try:
                        st = os.stat(path)
                    except OSError:
                        continue
                    out[path] = (path, st.st_size, st.st_mtime)
    return list(out.values())


class MetadataWorker:
    """Feeds books to the child process; `callback(id, result | None)` runs in a thread."""

    def __init__(self, callback, done):
        self._callback, self._done = callback, done
        self._queue, self._lock, self._running = [], threading.Lock(), False
        self._proc = None
        self._stopped = False

    def submit(self, jobs):
        """jobs: [(id, path, cover_path)]"""
        with self._lock:
            queued = {j[0] for j in self._queue}
            self._queue += [j for j in jobs if j[0] not in queued]
            if self._running or not self._queue:
                return
            self._running = True
        threading.Thread(target=self._run, daemon=True).start()

    def stop(self):
        self._stopped = True
        if self._proc:
            self._proc.kill()

    def _spawn(self):
        env = dict(os.environ, PYTHONPATH=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        command = [sys.executable, "--scanner"] if getattr(sys, "frozen", False) else \
            [sys.executable, "-m", "arclibra.scanner"]
        self._proc = subprocess.Popen(command, env=env, text=True, creationflags=NO_WINDOW,
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def _run(self):
        self._spawn()
        while not self._stopped:
            with self._lock:
                if not self._queue:
                    self._running = False
                    proc = self._proc        # a new run may replace self._proc from here on
                    break
                job = self._queue.pop(0)
            line = ""
            try:
                self._proc.stdin.write(json.dumps(job) + "\n")
                self._proc.stdin.flush()
                line = self._proc.stdout.readline()
            except OSError:
                pass
            if self._stopped:
                return
            if not line:                     # child crashed on this file: skip it, start over
                self._proc.kill()
                self._proc.wait()
                self._spawn()
            self._callback(job[0], json.loads(line) if line else None)
        else:
            return
        proc.stdin.close()
        proc.wait()
        self._done()


def extract(path, cover_path):
    """An empty cover_path leaves the cover alone."""
    kind = sniff(path)
    if kind == "pdf":
        from .formats.pdf import PdfDocument
        doc = PdfDocument(path)
        w, _ = doc.page_size(0)
        if cover_path:
            doc.render(0, COVER_WIDTH / w).write_to_png(cover_path)
        return {"title": doc.title, "author": doc.author}
    book = open_reflowable(path, kind)
    try:
        data = cover_path and book.cover()
    except Exception:
        data = None
    if data:
        _save_cover(data, cover_path)
    return {"title": book.title, "author": book.author}


def _save_cover(data, cover_path):
    import gi
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf, GLib
    try:
        loader = GdkPixbuf.PixbufLoader()
        loader.connect("size-prepared", lambda l, w, h: l.set_size(COVER_WIDTH, max(1, min(1000, h * COVER_WIDTH // w))))
        loader.write(data)
        loader.close()
        loader.get_pixbuf().savev(cover_path, "png", ["compression"], ["3"])
    except (GLib.Error, AttributeError):
        pass     # unreadable cover: the UI draws a generated one


def main():
    for line in sys.stdin:
        _, path, cover_path = json.loads(line)
        try:
            result = extract(path, cover_path)
        except BookError as e:
            result = {"error": str(e)}
        except Exception as e:
            result = {"error": f"{type(e).__name__}: {e}"}
        print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
