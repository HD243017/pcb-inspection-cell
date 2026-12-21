import json
import logging
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

import photo_server as api
from cleanup import clean

DAY = "20261217"
JPG = "115520_PCB-02_FAIL_parts.jpg"
RAW = "115520_PCB-02_FAIL_raw.png"
URL = "/" + DAY + "/" + JPG


class TestImages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name).resolve() / "station_data"
        d = cls.root / DAY
        d.mkdir(parents=True)
        (d / JPG).write_bytes(b"jpg")
        (d / RAW).write_bytes(b"png")
        (cls.root / "results.csv").touch()
        (cls.root / "outbox.jsonl").touch()
        cls.http = api.server(cls.root, port=0)
        cls.addClassCleanup(cls.http.server_close)
        threading.Thread(target=cls.http.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.http.shutdown)

    def request(self, path, method="GET"):
        conn = HTTPConnection(*self.http.server_address, timeout=10)
        try:
            conn.request(method, path)
            response = conn.getresponse()
            self.assertEqual(response.getheader("Access-Control-Allow-Origin"), "*")
            return response.status, response.read(), response.getheader("Content-Type")
        finally:
            conn.close()

    def test_read(self):
        with self.assertLogs(level=logging.INFO):
            self.assertEqual(self.request(URL), (200, b"jpg", "image/jpeg"))
        self.assertEqual(self.request(URL, "HEAD")[:2], (200, b""))
        self.assertEqual(self.request("/" + DAY + "/" + RAW), (200, b"png", "image/png"))

    def test_denied(self):
        for url in ["/", "/results.csv", "/outbox.jsonl", "/../station_config.json",
                    "/%2e%2e/station_config.json", "/20261217/", "/nothing.jpg",
                    URL + ".tmp", URL.replace("02", "03"), "/" + DAY + "/%2e%2e%2f" + JPG]:
            self.assertEqual(self.request(url)[0], 404, url)
        self.assertEqual(self.request(URL, "POST")[0], 501)

    def test_health(self):
        for gb in [19, 21]:
            with patch.object(api, "free_gb", return_value=gb):
                data = json.loads(self.request("/health")[1])
                self.assertEqual(data["ok"], gb >= 20)
                if gb < 20:
                    self.assertEqual(data["reason"], "disk_low")

    def test_expiry(self):
        with tempfile.TemporaryDirectory() as tmp, patch("cleanup.free_gb", return_value=100):
            root = Path(tmp).resolve()
            for name in ["results.csv", "outbox.jsonl"]:
                (root / name).touch()
            for day in ["20260101", "20261101", DAY]:
                (root / day).mkdir()
                for name in [RAW, JPG, "other.png"]:
                    (root / day / name).touch()
            clean(root, False, date(2026, 12, 17))
            self.assertTrue((root / "20260101" / JPG).exists())
            clean(root, True, date(2026, 12, 17))
            self.assertFalse((root / "20260101" / JPG).exists())
            self.assertFalse((root / "20261101" / RAW).exists())
            for name in ["results.csv", "outbox.jsonl", "20260101/other.png",
                         "20261101/" + JPG, DAY + "/" + RAW]:
                self.assertTrue((root / name).exists())

    def test_parallel(self):
        with ThreadPoolExecutor(10) as pool:
            for status, body, _ in pool.map(self.request, [URL] * 1000):
                self.assertEqual((status, body), (200, b"jpg"))


if __name__ == "__main__":
    unittest.main()
