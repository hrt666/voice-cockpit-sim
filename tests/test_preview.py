"""Exercise the local preview through the HTTP paths used by the browser."""

import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from threading import Barrier, Thread

from cabin.preview import PanelServer


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.server = PanelServer(0)
        self.addCleanup(self.server.server_close)
        thread = Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(self.server.shutdown)

    def request(self, path, action=None, headers=None):
        connection = HTTPConnection(*self.server.server_address, timeout=5)
        headers = dict(headers or {})
        try:
            if action is None:
                connection.request("GET", path, headers=headers)
            else:
                headers["Content-Type"] = "application/json"
                body = json.dumps(action, ensure_ascii=False).encode("utf-8")
                connection.request("POST", path, body=body, headers=headers)
            response = connection.getresponse()
            body = response.read().decode("utf-8")
            if response.headers.get_content_type() == "application/json":
                body = json.loads(body)
            return response.status, body
        finally:
            connection.close()

    def test_open_page_and_read_initial_panel(self):
        self.assertEqual("127.0.0.1", self.server.server_address[0])
        status, html = self.request("/")
        self.assertEqual(200, status)
        self.assertIn("座舱控制台", html)
        self.assertIn("/api/panel", html)
        self.assertIn("/api/action", html)
        status, panel = self.request("/api/panel")
        self.assertEqual(200, status)
        self.assertEqual("parked", panel["state"]["motion"])
        self.assertEqual("unknown", panel["seat"])
        self.assertEqual(0, panel["seq"])

    def test_tool_update_returns_ordered_receipt_and_persisted_state(self):
        origin = "http://127.0.0.1:" + str(self.server.server_port)
        status, update = self.request(
            "/api/action", {"op": "tool", "id": "go", "name": "nav.start",
                            "args": {"poi_id": "north_station"}}, {"Origin": origin},
        )
        self.assertEqual(200, status)
        self.assertEqual("ok", update["reply"]["status"])
        status, panel = self.request("/api/panel")
        self.assertEqual(200, status)
        self.assertEqual(update["panel"], panel)
        self.assertEqual("north_station", panel["state"]["navigation"]["destination"])
        rows = panel["events"]
        self.assertEqual(sorted(row["seq"] for row in rows), [row["seq"] for row in rows])
        kinds = [row["kind"] for row in rows if row["data"].get("id") == "go"]
        self.assertLess(kinds.index("tool.request"), kinds.index("tool.commit"))
        self.assertLess(kinds.index("tool.commit"), kinds.index("tool.receipt"))

    def test_bad_http_action_leaves_prior_state_and_history_intact(self):
        action = {"op": "manual", "domain": "climate", "args": {"seat": "passenger", "celsius": 24}}
        status, update = self.request("/api/action", action)
        self.assertEqual(200, status)
        action["args"]["celsius"] = 35
        status, error = self.request("/api/action", action)
        self.assertEqual(400, status)
        self.assertIn("error", error)
        self.assertEqual((200, update["panel"]), self.request("/api/panel"))

    def test_panel_refuses_foreign_host_and_origin(self):
        for headers in ({"Host": "example.invalid"}, {"Origin": "https://example.invalid"}):
            with self.subTest(headers=headers):
                status, _ = self.request("/api/action", {"op": "reset"}, headers)
                self.assertEqual(403, status)
        _, panel = self.request("/api/panel")
        self.assertEqual(0, panel["seq"])

    def test_concurrent_copies_of_request_produce_one_commit(self):
        workers = 4
        barrier = Barrier(workers)
        action = {"op": "tool", "id": "volume", "name": "media.set", "args": {"volume": 30}}

        def send():
            barrier.wait(timeout=5)
            return self.request("/api/action", action)

        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = [executor.submit(send) for _ in range(workers)]
            updates = [future.result(timeout=6) for future in futures]
        self.assertTrue(all(status == 200 and update["reply"]["status"] == "ok"
                            for status, update in updates))
        status, panel = self.request("/api/panel")
        self.assertEqual(200, status)
        self.assertEqual(30, panel["state"]["media"]["volume"])
        kinds = [row["kind"] for row in panel["events"] if row["data"].get("id") == "volume"]
        self.assertEqual(1, kinds.count("tool.commit"))
        self.assertEqual(workers, kinds.count("tool.request"))
        self.assertEqual(workers, kinds.count("tool.receipt"))


if __name__ == "__main__":
    unittest.main()
