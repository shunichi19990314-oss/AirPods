import http.client
import json
import threading
import unittest
from unittest.mock import patch

from airpods_checker.app import create_server


class AppHTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = create_server("127.0.0.1", 0)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.port = cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def request(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        data = response.read()
        result = (response.status, response.getheaders(), data)
        connection.close()
        return result

    def test_status_returns_platform_and_ready_state(self):
        status_data = {
            "ready": True,
            "reason": "ready",
            "message": "ready",
            "setup": [],
        }
        with patch("airpods_checker.app.bluetooth_status", return_value=status_data):
            with patch("airpods_checker.app.platform.machine", return_value="aarch64"):
                code, _headers, body = self.request("GET", "/api/status")
        payload = json.loads(body)
        self.assertEqual(code, 200)
        self.assertTrue(payload["ready"])
        self.assertEqual(payload["architecture"], "arm64")
        self.assertNotIn("address", payload)

    def test_static_app_is_served_without_an_external_dependency(self):
        code, headers, body = self.request("GET", "/")
        self.assertEqual(code, 200)
        self.assertIn("text/html", dict(headers)["Content-Type"])
        self.assertIn(b"AirPods Check", body)

    def test_cross_origin_scan_is_rejected(self):
        body = json.dumps({"seconds": 5})
        code, _headers, payload = self.request(
            "POST",
            "/api/scan",
            body=body,
            headers={
                "Content-Type": "application/json",
                "Origin": "https://untrusted.example",
            },
        )
        self.assertEqual(code, 403)
        self.assertEqual(json.loads(payload)["error"], "cross_origin_request")

    def test_dns_rebinding_host_is_rejected_on_local_only_server(self):
        body = json.dumps({"seconds": 5})
        attacker_host = f"attacker.example:{self.port}"
        code, _headers, payload = self.request(
            "POST",
            "/api/scan",
            body=body,
            headers={
                "Content-Type": "application/json",
                "Host": attacker_host,
                "Origin": f"http://{attacker_host}",
            },
        )
        self.assertEqual(code, 403)
        self.assertEqual(json.loads(payload)["error"], "cross_origin_request")

    def test_same_origin_scan_returns_scan_result(self):
        scan_result = {
            "ok": True,
            "elapsed_seconds": 5.0,
            "devices": [],
            "count": 0,
            "airpods_candidates": 0,
        }
        body = json.dumps({"seconds": 5})
        with patch("airpods_checker.app.scan_nearby_devices", return_value=scan_result) as scan:
            code, _headers, payload = self.request(
                "POST",
                "/api/scan",
                body=body,
                headers={
                    "Content-Type": "application/json",
                    "Origin": f"http://127.0.0.1:{self.port}",
                },
            )
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(payload)["ok"])
        scan.assert_called_once_with(5)

    def test_unknown_static_paths_are_not_served(self):
        code, _headers, _body = self.request("GET", "/static/../../README.md")
        self.assertEqual(code, 404)

    def test_shutdown_endpoint_stops_the_local_server(self):
        server = create_server("127.0.0.1", 0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=3)
        try:
            connection.request("POST", "/api/shutdown")
            response = connection.getresponse()
            self.assertEqual(response.status, 200)
            self.assertTrue(json.loads(response.read())["ok"])
            thread.join(timeout=3)
            self.assertFalse(thread.is_alive())
        finally:
            connection.close()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
