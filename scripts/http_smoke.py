"""Strict real loopback HTTP smoke test, for a host allowing local sockets."""
import sys
import tempfile
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from outlory import dashboard, demo


def check_http(req, host):
    """Check all expectations even when Python optimization is enabled."""
    status, headers, body = req("GET", "/", host)
    if status != 200 or b"Deadline missed" not in body:
        raise RuntimeError("missing dashboard or expected missed deadline")
    if (headers.get("Cache-Control") != "no-store"
            or headers.get("X-Content-Type-Options") != "nosniff"
            or headers.get("X-Frame-Options") != "DENY"
            or "default-src 'none'" not in headers.get("Content-Security-Policy", "")):
        raise RuntimeError("missing dashboard security headers")
    for method, path, header, expected in (
        ("GET", "/", "invalid.local", 403),
        ("GET", "/missing", host, 404),
        ("HEAD", "/", host, 200),
        ("POST", "/", host, 501),
    ):
        status, _, body = req(method, path, header)
        if status != expected or (method == "HEAD" and body):
            raise RuntimeError("unexpected response for " + method + " " + path)


def smoke():
    with tempfile.TemporaryDirectory(prefix="outlory-http-smoke-") as tmp:
        folder = Path(tmp) / "demo"
        result = demo.run(folder)
        db = Path(result["database"])
        before = db.read_bytes()
        # PermissionError is not skipped or treated as success.
        with dashboard.create_server(db, 0) as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                host = f"127.0.0.1:{server.server_port}"

                def req(method, path, header):
                    connection = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
                    try:
                        connection.request(method, path, headers={"Host": header})
                        response = connection.getresponse()
                        return response.status, dict(response.getheaders()), response.read()
                    finally:
                        connection.close()

                check_http(req, host)
                if db.read_bytes() != before:
                    raise RuntimeError("dashboard changed the database")
            finally:
                server.shutdown()
                worker.join(timeout=5)
        print("LIVE_LOOPBACK_HTTP_PASS (local HTTP client, not browser or external delivery)")


if __name__ == "__main__":
    smoke()
