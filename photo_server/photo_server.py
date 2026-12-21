"""Read-only inspection images. Python 3.10+."""
import argparse
import ipaddress
import json
import logging
import re
import shutil
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from logging.handlers import RotatingFileHandler
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1] / "data" / "station_data"
LAN = ipaddress.ip_network("192.168.0.0/24")
NAME = re.compile(r"[0-9]{6}_(PCB-[0-4][0-9]|unknown)_(PASS|FAIL|RETEST)_(parts\.jpg|anom\.jpg|raw\.png)")
CONFIG = json.loads(Path(__file__).with_name("settings.json").read_text(encoding="utf-8"))


def safe_child(parent, name):
    path = parent / name
    if path.is_symlink() or path.resolve() != path:
        raise ValueError("linked path")
    return path


def day_folder(root, day):
    if not re.fullmatch("[0-9]{8}", day):
        raise ValueError("date")
    datetime.strptime(day, "%Y%m%d")
    return safe_child(root, day)


def free_gb(root):
    return shutil.disk_usage(root).free / 1024**3


class Images(BaseHTTPRequestHandler):
    timeout = 8

    def log_message(self, fmt, *args):
        pass

    def log_request(self, code="-", size="-"):
        logging.info("%s %r %s", self.client_address[0], self.requestline, code)

    def end_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        ip = ipaddress.ip_address(self.client_address[0])
        if not (ip.is_loopback or ip in LAN):
            return self.send_error(403)
        root = self.server.root
        path = unquote(self.path.partition("?")[0])
        if path == "/health":
            return self.health(root)
        try:
            prefix, date, name = path.split("/")
            if prefix or not NAME.fullmatch(name):
                raise ValueError
            image = safe_child(day_folder(root, date), name)
            if not image.is_file():
                raise ValueError
            stream = image.open("rb")
        except (ValueError, OSError, RuntimeError):
            return self.send_error(404)
        with stream:
            self.send_response(200)
            self.send_header("Content-Type", "image/png" if name.endswith(".png") else "image/jpeg")
            self.send_header("Content-Length", str(stream.seek(0, 2)))
            stream.seek(0)
            self.send_header("Cache-Control", "public, max-age=86400, immutable")
            self.end_headers()
            if self.command == "GET":
                try:
                    shutil.copyfileobj(stream, self.wfile)
                except (ConnectionError, TimeoutError):
                    pass

    def health(self, root):
        try:
            gb = free_gb(root)
            day = day_folder(root, datetime.now().strftime("%Y%m%d"))
            count = sum(1 for p in day.iterdir() if NAME.fullmatch(p.name)
                        and not p.is_symlink() and p.is_file()) if day.is_dir() else 0
            info = dict(ok=True, free_gb=round(gb, 2), today_files=count, started=self.server.started)
            if gb < CONFIG["min_free_gb"]:
                info.update(ok=False, reason="disk_low")
        except (OSError, ValueError, RuntimeError):
            info = dict(ok=False, reason="storage_error")
        body = json.dumps(info).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command == "GET":
            self.wfile.write(body)


def server(root, host="127.0.0.1", port=8000):
    if root.is_symlink() or root.resolve() != root.absolute() or not root.is_dir():
        raise ValueError("Expected a real station_data directory")
    http = ThreadingHTTPServer((host, port), Images)
    http.root = root.resolve()
    http.started = datetime.now().astimezone().isoformat()
    return http


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()
    ROOT.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s",
                        handlers=[RotatingFileHandler(ROOT.parent / "photo_access.log",
                                                      maxBytes=5000000, backupCount=3)])
    with server(ROOT, args.host) as http:
        http.serve_forever()
