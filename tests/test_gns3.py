import base64
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from labforge.gns3 import GNS3, GNS3Error

TEMPLATES = [{"name": "c7200", "template_id": "t-1"}, {"name": "VPCS", "template_id": "t-2"}]


class Handler(BaseHTTPRequestHandler):
    calls = []

    def log_message(self, *a):
        pass

    def _send(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _handle(self, method):
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length)) if length else None
        Handler.calls.append((method, self.path, body, self.headers.get("Authorization")))
        if self.headers.get("Authorization") != "Basic " + base64.b64encode(b"admin:secret").decode():
            return self._send(401, {"message": "Unauthorized"})
        if self.path == "/v2/version":
            return self._send(200, {"version": "2.2.61"})
        if self.path == "/v2/templates":
            return self._send(200, TEMPLATES)
        if self.path == "/v2/projects" and method == "POST":
            return self._send(201, {"project_id": "p-1", "name": body["name"]})
        if self.path == "/v2/projects/p-1/templates/t-1":
            return self._send(201, {"node_id": "n-1", "name": "R1", "ports": []})
        if self.path == "/v2/projects/p-1/nodes/n-1" and method == "PUT":
            return self._send(200, {"node_id": "n-1", "name": body["name"], "ports": []})
        if self.path == "/v2/projects/p-1/links/l-1" and method == "PUT":
            return self._send(200, {"link_id": "l-1", **body})
        return self._send(404, {"message": f"no route {self.path}"})

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def do_PUT(self):
        self._handle("PUT")


class TestGNS3(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        Handler.calls.clear()
        self.api = GNS3(self.url, "admin", "secret")

    def test_version_with_auth(self):
        self.assertEqual(self.api.version(), "2.2.61")

    def test_bad_password(self):
        with self.assertRaises(GNS3Error) as ctx:
            GNS3(self.url, "admin", "faux").version()
        self.assertIn("401", str(ctx.exception))

    def test_template_lookup_case_insensitive(self):
        self.assertEqual(self.api.template_id("vpcs"), "t-2")
        with self.assertRaises(GNS3Error) as ctx:
            self.api.template_id("c3600")
        self.assertIn("c7200", str(ctx.exception))

    def test_add_node_renames(self):
        node = self.api.add_node("p-1", "t-1", "EDGE", 10, 20)
        self.assertEqual(node["name"], "EDGE")
        self.assertEqual(Handler.calls[0][2], {"x": 10, "y": 20, "compute_id": "local"})
        self.assertEqual(Handler.calls[1][:3], ("PUT", "/v2/projects/p-1/nodes/n-1", {"name": "EDGE"}))

    def test_suspend_link(self):
        self.api.suspend_link("p-1", "l-1", True)
        self.assertEqual(Handler.calls[-1][2], {"suspend": True})

    def test_404_message(self):
        with self.assertRaises(GNS3Error) as ctx:
            self.api.request("GET", "/nope")
        self.assertIn("no route", str(ctx.exception))

    def test_unreachable(self):
        with self.assertRaises(GNS3Error):
            GNS3("http://127.0.0.1:1", timeout=2).version()


if __name__ == "__main__":
    unittest.main()
