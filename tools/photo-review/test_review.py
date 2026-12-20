import io
import json
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener

from PIL import Image
from review import Handler, LocalServer, Store, capture_time, similar_groups

urlopen = build_opener(ProxyHandler({})).open


def photo(key, captured, dhash="0000000000000000"):
    return {"id": key, "captured": captured, "dhash": dhash}


def image_bytes(colour, date=None):
    image = Image.new("RGB", (40, 30), colour)
    exif = Image.Exif()
    if date:
        exif[306] = date
    output = io.BytesIO()
    image.save(output, format="JPEG", exif=exif)
    return output.getvalue()


def archive(entries):
    result = io.BytesIO()
    with zipfile.ZipFile(result, "w") as output:
        for name, data in entries:
            output.writestr(name, data)
    result.seek(0)
    return result


class ReviewTest(unittest.TestCase):
    def test_local_http_review_flow(self):
        with tempfile.TemporaryDirectory() as directory:
            server = LocalServer(("127.0.0.1", 0), Handler)
            server.store = Store(directory)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_port}"

            def post(path, body):
                with urlopen(Request(base + path, data=body, method="POST")) as response:
                    return json.load(response)

            try:
                with urlopen(base) as response:
                    self.assertIn(b"Keepers photo review", response.read())
                data = archive([("one.jpg", image_bytes("red")), ("two.jpg", image_bytes("blue"))])
                self.assertEqual(post("/api/import", data.read())["added"], 2)
                with urlopen(base + "/api/state") as response:
                    photos = json.load(response)["photos"]
                key = photos[0]["id"]
                post("/api/favourite", json.dumps({"id": key, "value": 1}).encode())
                with urlopen(base + "/thumb/" + key) as response:
                    self.assertEqual(response.headers.get_content_type(), "image/jpeg")
                with urlopen(base + "/api/export") as response:
                    exported = json.load(response)
                self.assertEqual(next(p for p in exported["photos"] if p["id"] == key)["favourite"], 1)
            finally:
                server.shutdown()
                thread.join()
                server.server_close()

    def test_capture_time(self):
        with Image.open(io.BytesIO(image_bytes("red", "2024:01:02 03:04:05"))) as image:
            self.assertEqual(capture_time(image), "2024-01-02T03:04:05")
        with Image.open(io.BytesIO(image_bytes("red"))) as image:
            self.assertIsNone(capture_time(image))

    def test_groups_require_time_and_similarity(self):
        photos = [
            photo("a", "2024-01-01T12:00:00"),
            photo("b", "2024-01-01T12:00:15"),
            photo("c", "2024-01-01T12:00:10", "ffffffffffffffff"),
            photo("d", "2024-01-01T13:00:00"),
            photo("e", None),
        ]
        self.assertEqual({frozenset(group) for group in similar_groups(photos)}, {
            frozenset(("a", "b")), frozenset(("c",)), frozenset(("d",)), frozenset(("e",))
        })

    def test_import_labels_and_comparisons_persist(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(directory)
            red = image_bytes("red")
            blue = image_bytes("blue")
            counts = store.import_zip(archive([
                ("event/red.jpg", red), ("copy.jpg", red), ("blue.jpg", blue),
                ("bad.jpg", b"not an image"), ("metadata.json", b"{}")
            ]))
            self.assertEqual(counts, {"added": 2, "duplicates": 1, "skipped": 1})
            photos = store.state()["photos"]
            first, second = (p["id"] for p in photos)
            store.favourite(first, 1)
            store.compare(first, second, second)
            reopened = Store(directory).state()
            self.assertEqual(next(p for p in reopened["photos"] if p["id"] == first)["favourite"], 1)
            self.assertEqual(reopened["comparisons"][0]["winner"], second)
            self.assertTrue((Path(directory) / "photos" / photos[0]["file"]).exists())
            store.compare(second, first, first)
            self.assertEqual(len(store.state()["comparisons"]), 1)
            store.favourite(first, None)
            with self.assertRaises(ValueError):
                store.compare(first, first, first)
            with self.assertRaises(ValueError):
                store.favourite("missing", 1)


if __name__ == "__main__":
    unittest.main()
