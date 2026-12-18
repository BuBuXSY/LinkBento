import http.server
import json
import os
from pathlib import Path
import select
import shutil
import socket
import socketserver
import ssl
from statistics import median
import subprocess
import sys
import tempfile
import threading
import unittest


ENTRY = Path(__file__).resolve().parents[1] / "linkbento.py"


class HTTPSFixture(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_HEAD(self):
        self.server.request_paths.append(self.path)
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/would-be-followed")
        else:
            self.send_response(204)
        self.end_headers()


def proxy_handler(destination, observed):
    class ProxyHandler(socketserver.StreamRequestHandler):
        def handle(self):
            request_line = self.rfile.readline(4096)
            observed.append(request_line)
            expected = f"CONNECT {destination[0]}:{destination[1]} HTTP/".encode()
            if not request_line.startswith(expected):
                return
            for _ in range(20):
                header = self.rfile.readline(4096)
                if header in (b"\r\n", b""):
                    break
            else:
                return
            with socket.create_connection(destination, timeout=3) as downstream:
                self.connection.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                peers = {self.connection: downstream, downstream: self.connection}
                while True:
                    readable, _, _ = select.select(list(peers), [], [], 3)
                    if not readable:
                        return
                    for source in readable:
                        try:
                            data = source.recv(16384)
                            if not data:
                                return
                            peers[source].sendall(data)
                        except OSError:
                            return
    return ProxyHandler


@unittest.skipUnless(shutil.which("openssl") and shutil.which("curl"), "OpenSSL and curl required")
class TestLink(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.cert = Path(temp.name) / "cert.pem"
        key = Path(temp.name) / "key.pem"
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
             "-nodes", "-days", "2", "-subj", "/CN=localhost", "-addext",
             "subjectAltName=IP:127.0.0.1", "-keyout", str(key), "-out", str(cls.cert)],
            capture_output=True, check=True,
        )
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), HTTPSFixture)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cls.cert, key)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        cls.paths = server.request_paths = []
        cls.observed = []
        proxy = socketserver.ThreadingTCPServer(
            ("127.0.0.1", 0), proxy_handler(server.server_address, cls.observed)
        )
        cls.target = f"https://127.0.0.1:{server.server_port}"
        cls.proxy = f"http://127.0.0.1:{proxy.server_address[1]}"
        for instance in (server, proxy):
            cls.addClassCleanup(instance.server_close)
            thread = threading.Thread(target=instance.serve_forever, daemon=True)
            thread.start()
            cls.addClassCleanup(thread.join, 2)
            cls.addClassCleanup(instance.shutdown)

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, str(ENTRY), *args], capture_output=True, text=True, timeout=10,
            env={**os.environ, "NO_PROXY": "*", "HTTPS_PROXY": "http://127.0.0.1:1"},
        )

    def test_direct_and_explicit_connect_proxy_ignore_ambient_settings(self):
        r = self.cli(self.target, "--proxy", self.proxy, "--ca-file", str(self.cert))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        direct, proxy = json.loads(r.stdout)["samples"]
        self.assertTrue(direct["ok"])
        self.assertTrue(proxy["ok"])
        self.assertEqual(direct["http_status"], 204)
        self.assertEqual(proxy["http_status"], 204)
        self.assertGreaterEqual(proxy["phase_ms"]["total"], 0)
        self.assertTrue(self.observed)
        self.assertNotIn(self.target, r.stdout)

    def test_repeat_alternates_routes_and_summarizes_only_verified_samples(self):
        r = self.cli(self.target, "--proxy", self.proxy, "--ca-file", str(self.cert), "--repeat", "3")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        data = json.loads(r.stdout)
        self.assertEqual(data["rounds"], 3)
        self.assertEqual(
            [(s["round"], s["path"]) for s in data["samples"]],
            [(1, "direct"), (1, "proxy"), (2, "proxy"), (2, "direct"), (3, "direct"), (3, "proxy")],
        )
        for path in ("direct", "proxy"):
            summary = data["summary"][path]
            totals = [s["phase_ms"]["total"] for s in data["samples"] if s["path"] == path]
            self.assertEqual((summary["successes"], summary["failures"]), (3, 0))
            self.assertEqual(summary["median_phase_ms"]["total"], round(median(totals), 3))

    def test_failed_proxy_samples_do_not_hide_successful_direct_route(self):
        with socket.socket() as non_listening:
            non_listening.bind(("127.0.0.1", 0))
            proxy = f"http://127.0.0.1:{non_listening.getsockname()[1]}"
            r = self.cli(self.target, "--proxy", proxy, "--ca-file", str(self.cert),
                         "--repeat", "2", "--timeout", "0.8")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        summary = json.loads(r.stdout)["summary"]
        self.assertEqual((summary["direct"]["successes"], summary["proxy"]["failures"]), (2, 2))
        self.assertIsNone(summary["proxy"]["median_phase_ms"])

    def test_curl_globs_do_not_generate_extra_requests(self):
        before = len(self.paths)
        r = self.cli(self.target + "/pattern{one,two}", "--ca-file", str(self.cert))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(len(self.paths) - before, 1)
        self.assertNotIn(self.paths[-1], ("/patternone", "/patterntwo"))

    def test_repeat_validation(self):
        for repeat in ("0", "11", "-1"):
            r = self.cli(self.target, "--repeat", repeat)
            self.assertEqual(r.returncode, 2)
            self.assertFalse(r.stdout)

    def test_redirect_is_not_followed(self):
        r = self.cli(self.target + "/redirect", "--ca-file", str(self.cert))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["samples"][0]["http_status"], 302)

    def test_untrusted_cert_fails_even_without_proxy(self):
        r = self.cli(self.target)
        self.assertEqual(r.returncode, 1)
        self.assertFalse(json.loads(r.stdout)["samples"][0]["ok"])

    def test_url_credentials_queries_fragments_rejected_without_echoing_value(self):
        cases = [
            ("https://a:topsecret@localhost",),
            ("https://localhost/top?token=topsecret",),
            ("https://localhost/#topsecret",),
            (self.target, "--proxy", "http://uid:topsecret@localhost:8080"),
        ]
        for args in cases:
            r = self.cli(*args)
            self.assertEqual(r.returncode, 2)
            self.assertNotIn("topsecret", r.stdout + r.stderr)
