"""Tiny HTTP relay: GET /<path>.mp3 streams the configured source through ffmpeg as a
clean MP3 (no ICY metadata, Content-Type audio/mpeg), which old DLNA renderers accept."""
import json
import signal
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

with open("/data/options.json", encoding="utf-8") as fh:
    OPTS = json.load(fh)

PORT = int(OPTS.get("port", 8099))
STREAMS = {s["path"].strip("/"): s["url"] for s in OPTS.get("streams", [])}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        key = self.path.lstrip("/").split("?")[0]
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
