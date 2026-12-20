#!/usr/bin/env python3
"""Local photo review for building preference datasets."""
import argparse
import hashlib
import json
import shutil
import sqlite3
import tempfile
import zipfile
from contextlib import contextmanager
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer
from urllib.parse import urlparse

from PIL import Image, ImageOps, UnidentifiedImageError

HERE = Path(__file__).resolve().parent
EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp"}
MAX_IMAGE_BYTES = 100 * 1024 * 1024


def capture_time(image):
    """Return a sortable local camera time when EXIF provides one."""
    try:
        exif = image.getexif()
        details = exif.get_ifd(34665) if 34665 in exif else {}
        value = details.get(36867) or exif.get(36867) or details.get(36868) or exif.get(36868) or exif.get(306)
        if not isinstance(value, str):
            return None
        return datetime.strptime(value[:19], "%Y:%m:%d %H:%M:%S").isoformat()
    except (ValueError, TypeError, OSError, KeyError):
        return None


def difference_hash(image):
    small = ImageOps.exif_transpose(image).convert("L").resize((9, 8))
    pixels = small.tobytes()
    value = 0
    for y in range(8):
        for x in range(8):
            value = (value << 1) | (pixels[y * 9 + x] > pixels[y * 9 + x + 1])
    return f"{value:016x}"


def similar_groups(photos):
    """Group close captures with similar visual hashes for review."""
    parent = {photo["id"]: photo["id"] for photo in photos}

    def root(key):
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    dated = sorted((p for p in photos if p["captured"]), key=lambda p: p["captured"])
    for index, left in enumerate(dated):
        left_time = datetime.fromisoformat(left["captured"])
        for right in dated[index + 1:index + 51]:
            if (datetime.fromisoformat(right["captured"]) - left_time).total_seconds() > 120:
                break
            if (int(left["dhash"], 16) ^ int(right["dhash"], 16)).bit_count() <= 10:
                parent[root(right["id"])] = root(left["id"])
    groups = {}
    for photo in photos:
        groups.setdefault(root(photo["id"]), []).append(photo["id"])
    return list(groups.values())


class Store:
    def __init__(self, directory):
        self.directory = Path(directory).resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        (self.directory / "photos").mkdir(exist_ok=True)
        (self.directory / "thumbs").mkdir(exist_ok=True)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS photos (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, file TEXT NOT NULL,
                    captured TEXT, dhash TEXT NOT NULL, favourite INTEGER
                );
                CREATE TABLE IF NOT EXISTS comparisons (
                    first TEXT NOT NULL, second TEXT NOT NULL, winner TEXT NOT NULL,
                    PRIMARY KEY (first, second)
                );
            """)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.directory / "review.sqlite3")
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def import_zip(self, archive):
        counts = {"added": 0, "duplicates": 0, "skipped": 0}
        with zipfile.ZipFile(archive) as source, self.connect() as db:
            for entry in source.infolist():
                name = Path(entry.filename).name
                suffix = Path(name).suffix.lower()
                if entry.is_dir() or suffix not in EXTENSIONS:
                    continue
                if entry.file_size > MAX_IMAGE_BYTES:
                    counts["skipped"] += 1
                    continue
                with tempfile.TemporaryFile() as temporary:
                    digest = hashlib.sha256()
                    with source.open(entry) as image_file:
                        while chunk := image_file.read(1024 * 1024):
                            digest.update(chunk)
                            temporary.write(chunk)
                    key = digest.hexdigest()
                    if db.execute("SELECT 1 FROM photos WHERE id = ?", (key,)).fetchone():
                        counts["duplicates"] += 1
                        continue
                    temporary.seek(0)
                    try:
                        with Image.open(temporary) as image:
                            captured = capture_time(image)
                            dhash = difference_hash(image)
                            thumb = ImageOps.exif_transpose(image)
                            thumb.thumbnail((480, 480))
                            thumb.convert("RGB").save(self.directory / "thumbs" / f"{key}.jpg", "JPEG")
                    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
                        counts["skipped"] += 1
                        continue
                    filename = key + suffix
                    temporary.seek(0)
                    with (self.directory / "photos" / filename).open("wb") as output:
                        shutil.copyfileobj(temporary, output)
                    db.execute("INSERT INTO photos VALUES (?, ?, ?, ?, ?, NULL)",
                               (key, name, filename, captured, dhash))
                    counts["added"] += 1
        return counts

    def state(self):
        with self.connect() as db:
            photos = [dict(row) for row in db.execute("SELECT * FROM photos ORDER BY captured, name, id")]
            comparisons = [dict(row) for row in db.execute("SELECT * FROM comparisons ORDER BY first, second")]
        return {"photos": photos, "groups": similar_groups(photos), "comparisons": comparisons}

    def favourite(self, key, value):
        if value is not None and (type(value) is not int or value not in (0, 1)):
            raise ValueError("Invalid favourite value")
        with self.connect() as db:
            if db.execute("UPDATE photos SET favourite = ? WHERE id = ?", (value, key)).rowcount != 1:
                raise ValueError("Photo not found")

    def compare(self, first, second, winner):
        if first == second or winner not in (first, second):
            raise ValueError("Choose two different photos and a winner")
        first, second = sorted((first, second))
        with self.connect() as db:
            if db.execute("SELECT count(*) FROM photos WHERE id IN (?, ?)", (first, second)).fetchone()[0] != 2:
                raise ValueError("Photo not found")
            db.execute("INSERT OR REPLACE INTO comparisons VALUES (?, ?, ?)", (first, second, winner))


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, body, content_type="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/state":
            return self.reply(200, self.server.store.state())
        if path == "/api/export":
            return self.reply(200, {"schemaVersion": 1, "exportedAt": datetime.now(timezone.utc).isoformat(),
                                    **self.server.store.state()})
        if path.startswith("/thumb/") or path.startswith("/photo/"):
            key = path.rsplit("/", 1)[-1]
            if len(key) != 64 or any(c not in "0123456789abcdef" for c in key):
                return self.reply(404, {})
            if path.startswith("/thumb/"):
                file = self.server.store.directory / "thumbs" / (key + ".jpg")
                content_type = "image/jpeg"
            else:
                with self.server.store.connect() as db:
                    row = db.execute("SELECT file FROM photos WHERE id = ?", (key,)).fetchone()
                if not row:
                    return self.reply(404, {})
                file = self.server.store.directory / "photos" / row["file"]
                content_type = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
                                ".webp": "image/webp", ".bmp": "image/bmp",
                                ".tif": "image/tiff", ".tiff": "image/tiff"}.get(file.suffix, "application/octet-stream")
            if file.is_file():
                return self.reply(200, file.read_bytes(), content_type)
            return self.reply(404, {})
        assets = {"/": ("index.html", "text/html; charset=utf-8"),
                  "/app.js": ("app.js", "text/javascript; charset=utf-8"),
                  "/style.css": ("style.css", "text/css; charset=utf-8")}
        if path in assets:
            name, content_type = assets[path]
            return self.reply(200, (HERE / name).read_bytes(), content_type)
        return self.reply(404, {})

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if path == "/api/import":
                if length <= 0:
                    raise ValueError("Empty upload")
                with tempfile.TemporaryFile() as archive:
                    remaining = length
                    while remaining:
                        chunk = self.rfile.read(min(1024 * 1024, remaining))
                        if not chunk:
                            raise ValueError("Incomplete upload")
                        archive.write(chunk)
                        remaining -= len(chunk)
                    archive.seek(0)
                    result = self.server.store.import_zip(archive)
                return self.reply(200, result)
            if length <= 0 or length > 4096:
                raise ValueError("Invalid request size")
            data = json.loads(self.rfile.read(length))
            if path == "/api/favourite":
                self.server.store.favourite(data["id"], data["value"])
            elif path == "/api/compare":
                self.server.store.compare(data["first"], data["second"], data["winner"])
            else:
                return self.reply(404, {})
            return self.reply(200, {"ok": True})
        except (ValueError, KeyError, OSError, zipfile.BadZipFile, RuntimeError) as error:
            return self.reply(400, {"error": str(error)})

    def log_message(self, format, *args):
        pass


class LocalServer(ThreadingHTTPServer):
    def server_bind(self):
        TCPServer.server_bind(self)
        self.server_name = "127.0.0.1"
        self.server_port = self.server_address[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=HERE.parents[1] / ".keepers-review")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    server = LocalServer(("127.0.0.1", args.port), Handler)
    server.store = Store(args.data)
    print(f"Open http://127.0.0.1:{server.server_port}  (data: {server.store.directory})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
