"""Persistent, incremental filesystem inventory for File Atlas."""

import hashlib
import json
import os
import sqlite3
import stat
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from atlas_analyze import analyze, content_tags


_KINDS = {"folder", "image", "code", "document", "archive", "audio", "video", "other"}
_STATUSES = {"new", "processed", "missing"}
_EXCLUDED_DIRS = {".atlas-trash", ".file-atlas"}
_METADATA = ("id", "root_id", "path", "name", "kind", "size", "mtime", "first_seen",
             "updated", "tags", "ai", "sha256", "status", "summary")
_PROJECTION = ", ".join("f." + key for key in _METADATA)
_DUPLICATES = """
    WITH duplicate_hashes AS (
        SELECT sha256 FROM files
        WHERE status != 'missing' AND sha256 != '' AND root_id IN (SELECT id FROM roots WHERE active=1)
        GROUP BY sha256 HAVING COUNT(DISTINCT path) > 1
    )
"""
_FILE_QUERY = """
    FROM files f LEFT JOIN duplicate_hashes d ON f.sha256 = d.sha256
"""
_DUPLICATE_FLAG = "(f.status != 'missing' AND d.sha256 IS NOT NULL) AS duplicate"


class Index:
    def __init__(self, db_path):
        self.db_path = Path(db_path).expanduser().resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._scan_lock = threading.Lock()
        self._database_files = {
            Path(str(self.db_path) + suffix) for suffix in ("", "-wal", "-shm", "-journal")
        }
        with self._connect() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS roots (
                    id INTEGER PRIMARY KEY,
                    path TEXT NOT NULL UNIQUE,
                    active INTEGER NOT NULL DEFAULT 1
                );
                CREATE TABLE IF NOT EXISTS files (
                    id INTEGER PRIMARY KEY,
                    root_id INTEGER NOT NULL REFERENCES roots(id),
                    path TEXT NOT NULL,
                    name TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    size INTEGER NOT NULL,
                    mtime REAL NOT NULL,
                    first_seen REAL NOT NULL,
                    updated REAL NOT NULL,
                    tags TEXT NOT NULL,
                    ai TEXT NOT NULL,
                    sha256 TEXT NOT NULL,
                    status TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    text TEXT NOT NULL,
                    signature TEXT NOT NULL,
                    UNIQUE (root_id, path)
                );
                CREATE INDEX IF NOT EXISTS files_sha256 ON files (sha256)
                    WHERE sha256 != '' AND status != 'missing';
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY,
                    time REAL NOT NULL,
                    path TEXT NOT NULL,
                    action TEXT NOT NULL,
                    file_id INTEGER NOT NULL REFERENCES files(id),
                    snapshot TEXT NOT NULL
                );
            """)
            # Reuse saved extracts, preserving the user's review state and timeline.
            if db.execute("PRAGMA user_version").fetchone()[0] < 1:
                for row in db.execute("SELECT id,name,tags,text FROM files WHERE kind != 'folder' ORDER BY id"):
                    tags = list(dict.fromkeys(json.loads(row["tags"]) + content_tags(row["name"], row["text"])))
                    db.execute("UPDATE files SET tags=? WHERE id=?", (json.dumps(tags, ensure_ascii=False), row["id"]))
                db.execute("PRAGMA user_version = 1")

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.db_path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def add_root(self, path):
        selected = Path(path).expanduser()
        info = selected.lstat()
        if _is_link(info) or not stat.S_ISDIR(info.st_mode):
            raise ValueError("Select a directory that is not a symbolic link.")
        root = selected.resolve(strict=True)
        if _is_excluded(root):
            raise ValueError("Select a directory outside File Atlas data and outputs.")
        with self._connect() as db:
            db.execute("""
                INSERT INTO roots (path) VALUES (?)
                ON CONFLICT(path) DO UPDATE SET active = 1
            """, (str(root),))
            return db.execute("SELECT id FROM roots WHERE path = ?", (str(root),)).fetchone()[0]

    def remove_root(self, root_id):
        with self._connect() as db:
            db.execute("UPDATE roots SET active = 0 WHERE id = ?", (root_id,))

    def roots(self):
        with self._connect() as db:
            rows = db.execute("SELECT id, path, active FROM roots ORDER BY id").fetchall()
        return [dict(row, active=bool(row["active"])) for row in rows]

    def scan(self):
        result = {"scanned": 0, "new": 0, "changed": 0, "restored": 0,
                  "missing": 0, "unchanged": 0, "errors": []}
        with self._scan_lock:
            for root in self.roots():
                if root["active"]:
                    self._scan_root(root, result)
        return result

    def _scan_root(self, root, result):
        root_id, root_path = root["id"], Path(root["path"])
        with self._connect() as db:
            previous = {
                Path(row["path"]): (row["signature"], row["status"])
                for row in db.execute("SELECT path, signature, status FROM files WHERE root_id = ?",
                                      (root_id,))
            }
        seen, failed = set(), set()
        changes = {}
        try:
            if root_path.resolve(strict=True) != root_path:
                raise OSError("directory path now contains a symbolic link")
        except (OSError, RuntimeError) as error:
            result["errors"].append(f"{root_path}: {error}")
            return
        pending = [] if _is_excluded(root_path) else [root_path]
        while pending:
            folder = pending.pop()
            try:
                info = folder.lstat()
                if _is_link(info) or not stat.S_ISDIR(info.st_mode):
                    raise OSError("directory is unavailable or has become a symbolic link")
                with os.scandir(folder) as listing:
                    entries = list(listing)
            except OSError as error:
                failed.add(folder)
                result["errors"].append(f"{folder}: {error}")
                continue
            if any(entry.name == ".atlas-output" for entry in entries):
                continue
            if folder != root_path:
                seen.add(folder)
                signature = _signature(info)
                if previous.get(folder, (None,))[0] != signature:
                    changes[folder] = _file_metadata(folder, info, signature, {"kind": "folder"})
            for entry in entries:
                path = Path(entry.path)
                if entry.name in _EXCLUDED_DIRS or path in self._database_files:
                    continue
                try:
                    path.as_posix().encode("utf-8")
                    # DirEntry.stat omits file identities on Windows.
                    info = path.lstat()
                    if _is_link(info):
                        continue
                    if stat.S_ISDIR(info.st_mode):
                        pending.append(path)
                    elif stat.S_ISREG(info.st_mode):
                        seen.add(path)
                        signature = _signature(info)
                        if previous.get(path, (None,))[0] != signature:
                            digest = _digest(path, info, signature)
                            analysis = analyze(path)
                            if _signature(path.lstat()) != signature:
                                raise OSError("file changed during analysis")
                            changes[path] = _file_metadata(path, info, signature, analysis, digest)
                except Exception as error:
                    failed.add(path)
                    result["errors"].append(f"{path}: {error}")
        self._commit_scan(root_id, previous, seen, failed, changes, result)

    def _commit_scan(self, root_id, previous, seen, failed, changes, result):
        now = time.time()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT active FROM roots WHERE id = ?", (root_id,)).fetchone()[0]:
                return
            result["scanned"] += len(seen)
            for path, values in changes.items():
                row = db.execute("SELECT id, signature, status FROM files WHERE root_id = ? AND path = ?",
                                 (root_id, str(path))).fetchone()
                if row is None:
                    cursor = db.execute("""
                        INSERT INTO files (root_id, first_seen, updated, status, path, name, kind,
                                           size, mtime, tags, ai, sha256, summary, text, signature)
                        VALUES (:root_id, :now, :now, 'new', :path, :name, :kind,
                                :size, :mtime, :tags, :ai, :sha256, :summary, :text, :signature)
                    """, dict(values, root_id=root_id, now=now))
                    file_id, action = cursor.lastrowid, "new"
                elif row["signature"] != values["signature"] or row["status"] == "missing":
                    file_id = row["id"]
                    action = "restored" if row["status"] == "missing" else "changed"
                    db.execute("""
                        UPDATE files SET name = :name, kind = :kind, size = :size, mtime = :mtime,
                            tags = :tags, ai = :ai, sha256 = :sha256, summary = :summary,
                            text = :text, signature = :signature, updated = :now, status = 'new'
                        WHERE id = :file_id
                    """, dict(values, file_id=file_id, now=now))
                else:
                    result["unchanged"] += 1
                    continue
                self._record_event(db, file_id, action, now)
                result[action] += 1
            for path, (_, status) in previous.items():
                if path in failed or path in changes:
                    continue
                if path in seen:
                    if status == "missing":
                        self._update_scanned_status(db, root_id, path, "new", "restored", now, result)
                    else:
                        result["unchanged"] += 1
                elif status != "missing" and failed.isdisjoint(path.parents):
                    self._update_scanned_status(db, root_id, path, "missing", "missing", now, result)

    def _update_scanned_status(self, db, root_id, path, status, action, now, result):
        row = db.execute("SELECT id, status FROM files WHERE root_id = ? AND path = ?",
                         (root_id, str(path))).fetchone()
        if row is not None and (row["status"] == "missing") != (status == "missing"):
            db.execute("UPDATE files SET status = ?, updated = ? WHERE id = ?", (status, now, row["id"]))
            self._record_event(db, row["id"], action, now)
            result[action] += 1

    def files(self):
        with self._connect() as db:
            rows = db.execute(
                f"{_DUPLICATES} SELECT {_PROJECTION}, {_DUPLICATE_FLAG} {_FILE_QUERY} "
                "ORDER BY f.updated DESC, f.id DESC"
            ).fetchall()
        return [_file_dict(row) for row in rows]

    def get(self, file_id):
        with self._connect() as db:
            row = db.execute(
                f"{_DUPLICATES} SELECT {_PROJECTION}, f.text, {_DUPLICATE_FLAG} {_FILE_QUERY} "
                "WHERE f.id = ?", (file_id,)
            ).fetchone()
        return _file_dict(row) if row is not None else None

    def search(self, q):
        terms = q.casefold().split()
        if not terms:
            return self.files()
        matches = []
        with self._connect() as db:
            rows = db.execute(
                f"{_DUPLICATES} SELECT {_PROJECTION}, f.text, {_DUPLICATE_FLAG} {_FILE_QUERY} "
                "WHERE f.status != 'missing' ORDER BY f.updated DESC, f.id DESC"
            )
            for row in rows:
                item = _file_dict(row)
                searchable = "\n".join([item["path"], item["kind"], item["ai"], item["summary"],
                                        item.pop("text"), *item["tags"]]).casefold()
                if all(term in searchable for term in terms):
                    matches.append(item)
        return matches

    def events(self, limit=200, offset=0):
        with self._connect() as db:
            rows = db.execute("SELECT time, path, action, file_id FROM events ORDER BY id DESC LIMIT ? OFFSET ?",
                              (limit, offset)).fetchall()
        return [dict(row) for row in rows]

    def mark(self, file_id, status, action):
        if status not in _STATUSES:
            raise ValueError(f"Unknown file status: {status}")
        now = time.time()
        with self._connect() as db:
            cursor = db.execute("UPDATE files SET status = ?, updated = ? WHERE id = ?",
                                (status, now, file_id))
            if not cursor.rowcount:
                raise KeyError(file_id)
            self._record_event(db, file_id, action, now)

    @staticmethod
    def _record_event(db, file_id, action, now):
        row = db.execute("SELECT kind, size, mtime, tags, ai, sha256, status, summary, path "
                         "FROM files WHERE id = ?", (file_id,)).fetchone()
        snapshot = dict(row, tags=json.loads(row["tags"]))
        db.execute("INSERT INTO events (time, path, action, file_id, snapshot) VALUES (?, ?, ?, ?, ?)",
                   (now, row["path"], action, file_id, json.dumps(snapshot, ensure_ascii=False)))


def _signature(info):
    return ":".join(map(str, (info.st_dev, info.st_ino, info.st_mode, info.st_size,
                              info.st_mtime_ns, info.st_ctime_ns)))


def _is_link(info):
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    )


def _is_excluded(path):
    return any(folder.name in _EXCLUDED_DIRS or os.path.lexists(folder / ".atlas-output")
               for folder in (path, *path.parents))


def _digest(path, info, signature):
    flags = (os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) |
             getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    digest = hashlib.sha256()
    with os.fdopen(os.open(path, flags), "rb") as source:
        opened = os.fstat(source.fileno())
        same_file = not opened.st_ino or (opened.st_dev, opened.st_ino) == (info.st_dev, info.st_ino)
        if not stat.S_ISREG(opened.st_mode) or not same_file:
            raise OSError("file changed before hashing")
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    if _signature(path.lstat()) != signature:
        raise OSError("file changed during hashing")
    return digest.hexdigest()


def _file_metadata(path, info, signature, analysis, digest=""):
    kind = analysis.get("kind", "other")
    return {
        "path": str(path), "name": path.name, "kind": kind if kind in _KINDS else "other",
        "size": info.st_size if digest else 0, "mtime": info.st_mtime, "signature": signature,
        "tags": json.dumps(analysis.get("tags", []), ensure_ascii=False),
        "ai": analysis.get("ai", ""), "sha256": digest,
        "summary": analysis.get("summary", ""), "text": analysis.get("text", ""),
    }


def _file_dict(row):
    return dict(row, tags=json.loads(row["tags"]), duplicate=bool(row["duplicate"]))
