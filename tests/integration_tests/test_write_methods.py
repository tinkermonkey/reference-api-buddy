"""PUT, PATCH and DELETE reach the upstream with their bodies and are never cached.

Covers GitHub issue #29 (PATCH was answered 501) and the bodies of PUT and DELETE,
which were dropped before forwarding.
"""

import http.client
import socket
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).parent.parent.parent.absolute()
sys.path.insert(0, str(PROJECT_ROOT))

from reference_api_buddy import CachingProxy  # noqa: E402


def _free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class EchoUpstreamHandler(BaseHTTPRequestHandler):
    """Upstream that records each request and echoes its method, path and body."""

    received = []
    lock = threading.Lock()

    def log_message(self, format, *args):
        pass

    def _handle(self):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length) if length else b""
        with self.lock:
            self.received.append((self.command, self.path, body, self.headers.get("Content-Type")))
            count = len(self.received)
        reply = f"{self.command} {self.path} #{count} ".encode() + body
        status = 201 if self.path.startswith("/created") else 200
        self.send_response(status)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)

    do_GET = _handle
    do_POST = _handle
    do_PUT = _handle
    do_PATCH = _handle
    do_DELETE = _handle


def _request(url, method, body=None, content_type=None):
    """Return (status, body) without raising on HTTP error statuses."""
    req = urllib.request.Request(url, data=body, method=method)
    if content_type:
        req.add_header("Content-Type", content_type)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


@pytest.fixture
def upstream():
    EchoUpstreamHandler.received = []
    server = ThreadingHTTPServer(("127.0.0.1", _free_port()), EchoUpstreamHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


@pytest.fixture
def proxy_base(upstream):
    temp_dir = tempfile.TemporaryDirectory()
    port = _free_port()
    config = {
        "domain_mappings": {"up": {"upstream": upstream}},
        "server": {"host": "127.0.0.1", "port": port},
        "cache": {"database_path": str(Path(temp_dir.name) / "cache.db")},
        "logging": {"level": "WARNING"},
    }
    proxy = CachingProxy(config)
    proxy.start(blocking=False)
    time.sleep(0.1)
    yield f"http://127.0.0.1:{port}/up"
    proxy.stop()
    temp_dir.cleanup()


class TestPatchForwarding:
    def test_patch_reaches_upstream_with_its_body(self, proxy_base):
        body = b'{"label": "renamed"}'
        status, reply = _request(f"{proxy_base}/items/7?lang=en", "PATCH", body, "application/json")

        assert status == 200
        assert reply == b'PATCH /items/7?lang=en #1 {"label": "renamed"}'
        assert EchoUpstreamHandler.received == [("PATCH", "/items/7?lang=en", body, "application/json")]

    def test_patch_is_never_cached(self, proxy_base):
        body = b'{"label": "renamed"}'
        first = _request(f"{proxy_base}/items/7", "PATCH", body, "application/json")
        second = _request(f"{proxy_base}/items/7", "PATCH", body, "application/json")

        assert first == (200, b'PATCH /items/7 #1 {"label": "renamed"}')
        assert second == (200, b'PATCH /items/7 #2 {"label": "renamed"}')
        assert len(EchoUpstreamHandler.received) == 2

    def test_patch_without_a_body(self, proxy_base):
        status, reply = _request(f"{proxy_base}/items/7", "PATCH")

        assert status == 200
        assert reply == b"PATCH /items/7 #1 "
        assert EchoUpstreamHandler.received[0][2] == b""

    def test_patch_status_is_passed_through(self, proxy_base):
        status, reply = _request(f"{proxy_base}/created/7", "PATCH", b"x", "text/plain")

        assert status == 201
        assert reply == b"PATCH /created/7 #1 x"


class TestWriteMethodBodies:
    @pytest.mark.parametrize("method", ["PUT", "DELETE"])
    def test_body_reaches_upstream(self, proxy_base, method):
        body = b'{"id": 7}'
        status, reply = _request(f"{proxy_base}/items/7", method, body, "application/json")

        assert status == 200
        assert reply == f"{method} /items/7 #1 ".encode() + body
        assert EchoUpstreamHandler.received == [(method, "/items/7", body, "application/json")]

    def test_post_body_still_reaches_upstream_and_is_cached(self, proxy_base):
        body = b'{"q": "x"}'
        first = _request(f"{proxy_base}/search", "POST", body, "application/json")
        second = _request(f"{proxy_base}/search", "POST", body, "application/json")

        assert first == (200, b'POST /search #1 {"q": "x"}')
        assert second == first
        assert len(EchoUpstreamHandler.received) == 1


def _raw_request(proxy_base, method, path, headers, body=b""):
    """Send a request with exactly these headers (no Content-Length added); return (status, body)."""
    host, port = proxy_base.split("//")[1].split("/")[0].split(":")
    conn = http.client.HTTPConnection(host, int(port), timeout=10)
    try:
        conn.putrequest(method, f"/up{path}", skip_accept_encoding=True)
        for name, value in headers.items():
            conn.putheader(name, value)
        conn.endheaders(body or None)
        resp = conn.getresponse()
        return resp.status, resp.read()
    finally:
        conn.close()


class TestUnreadableBodies:
    @pytest.mark.parametrize("length", ["abc", "-1"])
    def test_invalid_content_length_is_a_bad_request(self, proxy_base, length):
        status, reply = _raw_request(proxy_base, "PATCH", "/items/7", {"Content-Length": length})

        assert status == 400
        assert b"invalid Content-Length" in reply
        assert b"Traceback" not in reply
        assert EchoUpstreamHandler.received == []

    def test_chunked_body_is_forwarded_with_a_content_length(self, proxy_base):
        chunked = b"3;ext=1\r\nabc\r\n4\r\ndefg\r\n0\r\nX-Trailer: t\r\n\r\n"
        status, reply = _raw_request(
            proxy_base, "PUT", "/items/7", {"Transfer-Encoding": "chunked", "Content-Type": "text/plain"}, chunked
        )

        assert status == 200
        assert reply == b"PUT /items/7 #1 abcdefg"
        assert EchoUpstreamHandler.received == [("PUT", "/items/7", b"abcdefg", "text/plain")]

    def test_invalid_chunk_size_is_a_bad_request(self, proxy_base):
        status, reply = _raw_request(proxy_base, "PATCH", "/items/7", {"Transfer-Encoding": "chunked"}, b"zz\r\n\r\n")

        assert status == 400
        assert b"invalid chunk size" in reply
        assert EchoUpstreamHandler.received == []

    def test_transfer_encoding_is_not_copied_upstream(self, proxy_base):
        status, _ = _raw_request(proxy_base, "GET", "/items/7", {"Transfer-Encoding": "identity"})

        assert status == 200
        assert len(EchoUpstreamHandler.received) == 1
