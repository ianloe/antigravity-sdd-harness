import http.server
import mimetypes
import os
import re
import sys
import urllib.parse
from pathlib import Path

HOST_RE = re.compile(r"^(localhost|127\.0\.0\.1)(:\d+)?$", re.IGNORECASE)


class HardenedStaticHandler(http.server.BaseHTTPRequestHandler):
    root_real: Path

    def _reject(self, code: int, msg: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(msg.encode("utf-8"))

    def do_GET(self) -> None:
        host = self.headers.get("Host", "")
        if not HOST_RE.match(host.strip()):
            self._reject(400, "Forbidden Host header")
            return

        raw_path = urllib.parse.urlsplit(self.path).path
        decoded = urllib.parse.unquote(raw_path)
        parts = [p for p in decoded.split("/") if p not in ("", ".")]

        # Reject dot files / hidden segments (e.g. /.env, /.git/config) and ..
        for part in parts:
            if part.startswith(".") or part == "..":
                self._reject(403, "Access to dot files or parent segments is forbidden")
                return

        candidate = self.root_real.joinpath(*parts) if parts else self.root_real
        try:
            resolved = candidate.resolve(strict=True)
        except OSError:
            self._reject(404, "Not found")
            return

        # Never follow symlinks out of root_real
        if resolved != self.root_real and not str(resolved).startswith(str(self.root_real) + "/"):
            self._reject(403, "Symlink escape forbidden")
            return

        if resolved.is_dir():
            index = resolved / "index.html"
            try:
                index_real = index.resolve(strict=True)
            except OSError:
                self._reject(403, "Directory listing disabled")
                return
            if not str(index_real).startswith(str(self.root_real) + "/"):
                self._reject(403, "Symlink escape forbidden")
                return
            resolved = index_real

        ctype, _ = mimetypes.guess_type(str(resolved))
        data = resolved.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args) -> None:
        sys.stdout.write(f"[preview] {self.address_string()} - {format % args}\n")
        sys.stdout.flush()


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit("Usage: static_server.py <root_dir> [port]")
    root = Path(sys.argv[1]).resolve(strict=True)
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 8095
    HardenedStaticHandler.root_real = root
    srv = http.server.ThreadingHTTPServer(("0.0.0.0", port), HardenedStaticHandler)
    print(f"Serving hardened static preview from {root} on :{port}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
