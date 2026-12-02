"""Tiny HTTP relay for old DLNA renderers.

GET /<path>.mp3   streams the configured source through ffmpeg as a clean MP3 (no ICY
                  metadata, Content-Type audio/mpeg), which old DLNA renderers accept.
GET /<path>.json  {"title": "<StreamTitle>"} - what the station says is on (ICY metadata,
                  e.g. "Program: Song, Artist"), cached briefly; CORS-open for dashboards.
"""
import json
import re
import signal
import subprocess
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

with open("/data/options.json", encoding="utf-8") as fh:
    OPTS = json.load(fh)

PORT = int(OPTS.get("port", 8099))
STREAMS = {s["path"].strip("/"): s["url"] for s in OPTS.get("streams", [])}


TITLE_TTL = 20  # seconds
_titles: dict[str, tuple[float, str | None]] = {}
_titles_lock = threading.Lock()


def _decode(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def icy_title(url: str) -> str | None:
    """Read the station's current StreamTitle from the first ICY metadata blocks."""
    req = urllib.request.Request(url, headers={"Icy-MetaData": "1", "User-Agent": "nrk-relay/1.2"})
    with urllib.request.urlopen(req, timeout=8) as r:
        metaint = int(r.headers.get("icy-metaint") or 0)
        if not metaint:
            return None
        for _ in range(4):  # metadata is sometimes empty in a block; try a few
            r.read(metaint)
            n = r.read(1)
            if not n:
                return None
            meta = _decode(r.read(n[0] * 16).rstrip(b"\0"))
            m = re.search(r"StreamTitle='(.*?)';", meta)
            if m and m.group(1).strip():
                return m.group(1).strip()
    return None


def cached_title(key: str, url: str) -> str | None:
    now = time.monotonic()
    with _titles_lock:
        hit = _titles.get(key)
        if hit and now - hit[0] < TITLE_TTL:
            return hit[1]
    try:
        title = icy_title(url)
    except Exception:  # noqa: BLE001 - a flaky station shouldn't break the relay
        title = None
    with _titles_lock:
        _titles[key] = (now, title)
    return title


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        key = self.path.lstrip("/").split("?")[0]
        if key.endswith(".json"):
            url = STREAMS.get(key[:-5])
            body = json.dumps({"title": cached_title(key[:-5], url) if url else None}).encode()
            self.send_response(200 if url else 404)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if key.endswith(".mp3"):
            key = key[:-4]
        url = STREAMS.get(key)
        if not url:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "audio/mpeg")
        self.end_headers()
        proc = subprocess.Popen(
            [
                "ffmpeg", "-loglevel", "error", "-nostdin",
                "-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "5",
                "-i", url, "-c:a", "copy", "-f", "mp3", "-",
            ],
            stdout=subprocess.PIPE,
        )
        try:
            while True:
                chunk = proc.stdout.read(8192)
                if not chunk:
                    break
                self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            proc.send_signal(signal.SIGKILL)
            proc.wait()

    def log_message(self, *args):  # silence per-request logging
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
