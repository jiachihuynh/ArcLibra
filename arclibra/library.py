"""SQLite library: books, watched folders, bookmarks and settings."""
import json
import os
import sqlite3
import time

from .text import fold



def _default_folder():
    """Book folder watched from the first launch: $ARCLIBRA_BOOKS or default-folder.txt beside run.sh."""
    try:
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "default-folder.txt"),
                  encoding="utf-8") as f:
            local = f.read().strip()
    except OSError:
        local = ""
    return os.environ.get("ARCLIBRA_BOOKS") or local


DEFAULT_FOLDER = _default_folder()


def data_dir():
    base = os.environ.get("XDG_DATA_HOME") or os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/.local/share")
    d = os.path.join(base, "arclibra")
    os.makedirs(os.path.join(d, "covers"), exist_ok=True)
    return d


DEFAULTS = {"theme": "light", "font": "", "zoom": 1.15, "line_height": 1.6, "width": 720, "paged": True,
            "sort": "recent", "layout": "grid", "sidebar": False, "window": [1180, 800], "maximized": False}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS books(
  id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL, title TEXT NOT NULL, author TEXT NOT NULL DEFAULT '',
  format TEXT NOT NULL, size INTEGER NOT NULL, mtime REAL NOT NULL, added REAL NOT NULL,
  opened REAL NOT NULL DEFAULT 0, location TEXT NOT NULL DEFAULT '', progress REAL NOT NULL DEFAULT 0,
  scanned INTEGER NOT NULL DEFAULT 0, hidden INTEGER NOT NULL DEFAULT 0, missing INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS folders(path TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS bookmarks(
  id INTEGER PRIMARY KEY, book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
  location TEXT NOT NULL, label TEXT NOT NULL, progress REAL NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS categories(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL);
CREATE TABLE IF NOT EXISTS book_categories(
  book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
  category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE CASCADE, PRIMARY KEY(book_id, category_id));
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

_ORDER = {"recent": "opened DESC, added DESC, title", "added": "added DESC, title"}


class Library:
    def __init__(self, directory=None):
        self.dir = directory or data_dir()
        self.db = sqlite3.connect(os.path.join(self.dir, "library.db"), isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL; PRAGMA foreign_keys=ON;" + _SCHEMA)
        if "favorite" not in [r["name"] for r in self.db.execute("PRAGMA table_info(books)")]:   # made by 1.0
            self.db.execute("ALTER TABLE books ADD COLUMN favorite INTEGER NOT NULL DEFAULT 0")
        if "edited" not in [r["name"] for r in self.db.execute("PRAGMA table_info(books)")]:     # made before 1.4
            for column in ("edited INTEGER NOT NULL DEFAULT 0", "publisher TEXT NOT NULL DEFAULT ''",
                           "published TEXT NOT NULL DEFAULT ''", "file_title TEXT NOT NULL DEFAULT ''",
                           "file_author TEXT NOT NULL DEFAULT ''"):      # as before the first edit
                self.db.execute("ALTER TABLE books ADD COLUMN " + column)
        self.settings = dict(DEFAULTS)
        for k, v in self.db.execute("SELECT key, value FROM settings"):
            self.settings[k] = json.loads(v)
        if DEFAULT_FOLDER and not self.settings.get("default_folder_added"):
            self.add_folder(DEFAULT_FOLDER)
            self.set("default_folder_added", True)

    def close(self):
        self.db.close()

    def set(self, key, value):
        if self.settings.get(key) != value:
            self.settings[key] = value
            self.db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (key, json.dumps(value)))

    def cover_path(self, book_id):
        return os.path.join(self.dir, "covers", f"{book_id}.png")

    def custom_cover(self, book_id):
        """Full-size cover chosen by the user; the file only exists then."""
        return os.path.join(self.dir, "covers", f"{book_id}-custom.jpg")

    # -- books -------------------------------------------------------------
    def books(self, query="", sort="recent", view="all"):
        """view: all, recent, favorite, deleted, fmt:<format> or cat:<id>"""
        where, args = "NOT hidden", ()
        if view == "deleted":
            where = "hidden"
        elif view == "recent":
            where, sort = "NOT hidden AND opened > 0", "recent"
        elif view == "favorite":
            where = "NOT hidden AND favorite"
        elif view.startswith("fmt:"):
            where, args = "NOT hidden AND format=?", (view[4:],)
        elif view.startswith("cat:"):
            where = "NOT hidden AND id IN (SELECT book_id FROM book_categories WHERE category_id=?)"
            args = (int(view[4:]),)
        rows = self.db.execute(f"SELECT * FROM books WHERE NOT missing AND {where} ORDER BY "
                               + _ORDER.get(sort, "title"), args).fetchall()
        if sort in ("title", "author"):
            rows.sort(key=lambda r: (fold(r[sort]) or "\uffff", fold(r["title"])))
        words = fold(query).split()
        if words:
            rows = [r for r in rows if all(w in fold(f"{r['title']} {r['author']} {os.path.basename(r['path'])}")
                                           for w in words)]
        return rows

    def counts(self):
        """{view: number of books} for every view."""
        out = dict(zip(("all", "recent", "favorite", "deleted"), self.db.execute(
            "SELECT count(*) FILTER (WHERE NOT hidden), count(*) FILTER (WHERE NOT hidden AND opened > 0), "
            "count(*) FILTER (WHERE NOT hidden AND favorite), count(*) FILTER (WHERE hidden) "
            "FROM books WHERE NOT missing").fetchone()))
        for key, n in self.db.execute(
                "SELECT 'fmt:' || format, count(*) FROM books WHERE NOT hidden AND NOT missing GROUP BY format "
                "UNION ALL SELECT 'cat:' || category_id, count(*) FROM book_categories JOIN books ON id = book_id "
                "WHERE NOT hidden AND NOT missing GROUP BY category_id"):
            out[key] = n
        return out

    def book(self, book_id):
        return self.db.execute("SELECT * FROM books WHERE id=?", (book_id,)).fetchone()

    def add(self, path, fmt, title, unhide=False):
        """Insert or refresh a file; returns its id."""
        path = os.path.abspath(path)
        st = os.stat(path)
        row = self.db.execute("SELECT * FROM books WHERE path=?", (path,)).fetchone()
        if row is None:
            row = self._moved(path, st.st_size)
            if row is not None:
                self.db.execute("UPDATE books SET path=?, mtime=?, missing=0 WHERE id=?",
                                (path, st.st_mtime, row["id"]))
        if row is None:
            return self.db.execute(
                "INSERT INTO books(path,title,format,size,mtime,added) VALUES(?,?,?,?,?,?)",
                (path, title, fmt, st.st_size, st.st_mtime, time.time())).lastrowid
        if row["size"] != st.st_size or (row["path"] == path and row["mtime"] != st.st_mtime):
            self.db.execute("UPDATE books SET size=?, mtime=?, scanned=0 WHERE id=?",
                            (st.st_size, st.st_mtime, row["id"]))
        self.db.execute("UPDATE books SET missing=0, hidden=hidden AND ? WHERE id=?", (not unhide, row["id"]))
        return row["id"]

    def _moved(self, path, size):
        """A known book whose file vanished and reappeared elsewhere keeps its progress."""
        for r in self.db.execute("SELECT * FROM books WHERE size=?", (size,)):
            if os.path.basename(r["path"]) == os.path.basename(path) and not os.path.exists(r["path"]):
                return r
        return None

    def set_metadata(self, book_id, title, author):
        """What the file says; never replaces what the user typed."""
        self.db.execute("UPDATE books SET title=iif(edited, title, ?), author=iif(edited, author, ?), scanned=1 WHERE id=?",
                        (title, author, book_id))

    def edit_metadata(self, book_id, title, author, publisher, published):
        self.db.execute("UPDATE books SET file_title=iif(edited, file_title, title), file_author=iif(edited, file_author, "
                        "author), title=?, author=?, publisher=?, published=?, edited=1 WHERE id=?",
                        (title, author, publisher, published, book_id))

    def reset_metadata(self, book_id):
        """Back to what the file says, once it has been scanned again."""
        for path in (self.custom_cover(book_id), self.cover_path(book_id)):
            if os.path.exists(path):
                os.remove(path)
        self.db.execute("UPDATE books SET edited=0, publisher='', published='', scanned=0 WHERE id=?", (book_id,))

    def changes(self, row):
        """Edited metadata to put into copies of the book, or None."""
        if not row["edited"]:
            return None
        cover = self.custom_cover(row["id"])
        return {"title": row["title"], "authors": [a.strip() for a in row["author"].split("&") if a.strip()],
                "publisher": row["publisher"], "published": row["published"],
                "cover": cover if os.path.exists(cover) else None}

    def mark_scanned(self, book_id):
        self.db.execute("UPDATE books SET scanned=1 WHERE id=?", (book_id,))

    def unscanned(self):
        return self.db.execute("SELECT id, path FROM books WHERE NOT scanned AND NOT hidden AND NOT missing").fetchall()

    def mark_opened(self, book_id):
        self.db.execute("UPDATE books SET opened=? WHERE id=?", (time.time(), book_id))

    def save_position(self, book_id, location, progress):
        self.db.execute("UPDATE books SET location=?, progress=? WHERE id=?", (location, progress, book_id))

    def hide(self, book_id):
        self.db.execute("UPDATE books SET hidden=1 WHERE id=?", (book_id,))

    def restore(self, book_id):
        self.db.execute("UPDATE books SET hidden=0 WHERE id=?", (book_id,))

    def set_favorite(self, book_id, on):
        self.db.execute("UPDATE books SET favorite=? WHERE id=?", (bool(on), book_id))

    def paths(self):
        return self.db.execute("SELECT id, path, size, mtime, missing FROM books").fetchall()

    def set_missing(self, book_id, missing):
        self.db.execute("UPDATE books SET missing=? WHERE id=?", (missing, book_id))

    # -- folders -----------------------------------------------------------
    def folders(self):
        return [r[0] for r in self.db.execute("SELECT path FROM folders ORDER BY path")]

    def add_folder(self, path):
        self.db.execute("INSERT OR IGNORE INTO folders VALUES(?)", (os.path.abspath(path),))

    def remove_folder(self, path):
        self.db.execute("DELETE FROM folders WHERE path=?", (path,))

    # -- categories --------------------------------------------------------
    def categories(self):
        return sorted(((r[0], r[1]) for r in self.db.execute("SELECT id, name FROM categories")),
                      key=lambda c: fold(c[1]))

    def add_category(self, name):
        """Id of the category called `name`, created when needed."""
        self.db.execute("INSERT OR IGNORE INTO categories(name) VALUES(?)", (name,))
        return self.db.execute("SELECT id FROM categories WHERE name=?", (name,)).fetchone()[0]

    def rename_category(self, category_id, name):
        """False when another category already has that name."""
        return self.db.execute("UPDATE OR IGNORE categories SET name=? WHERE id=?", (name, category_id)).rowcount > 0

    def remove_category(self, category_id):
        self.db.execute("DELETE FROM categories WHERE id=?", (category_id,))

    def book_categories(self, book_id):
        return {r[0] for r in self.db.execute("SELECT category_id FROM book_categories WHERE book_id=?", (book_id,))}

    def set_category(self, book_id, category_id, on):
        self.db.execute("INSERT OR IGNORE INTO book_categories VALUES(?,?)" if on else
                        "DELETE FROM book_categories WHERE book_id=? AND category_id=?", (book_id, category_id))

    # -- bookmarks ---------------------------------------------------------
    def bookmarks(self, book_id):
        return self.db.execute("SELECT * FROM bookmarks WHERE book_id=? ORDER BY progress", (book_id,)).fetchall()

    def add_bookmark(self, book_id, location, label, progress):
        self.db.execute("INSERT INTO bookmarks(book_id,location,label,progress,created) VALUES(?,?,?,?,?)",
                        (book_id, location, label, progress, time.time()))

    def remove_bookmark(self, bookmark_id):
        self.db.execute("DELETE FROM bookmarks WHERE id=?", (bookmark_id,))
