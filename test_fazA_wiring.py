"""Core wiring tests: zero unwired /api/v2/* endpoints, no Assistant drawer, and core v2 HTTP endpoints."""

from __future__ import annotations

import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from urllib.request import Request, urlopen

from app import create_server

ROOT = Path(__file__).resolve().parent


class CoreWiringTests(unittest.TestCase):
    def test_zero_unwired_v2_endpoints_in_web_js(self) -> None:
        app_src = (ROOT / "app.py").read_text(encoding="utf-8")
        endpoints = set(re.findall(r'"(v2/[a-z0-9-]+)"', app_src))
        endpoints.update(m.removeprefix("/api/") for m in re.findall(r'"(/api/v2/[a-z0-9-]+)"', app_src))
        self.assertGreaterEqual(len(endpoints), 10)

        active_js = ["boot.js", "ui.js", "mvp.js", "mail.js", "v2_ui.js"]
        web_js = "\n".join((ROOT / "web" / f).read_text(encoding="utf-8") for f in active_js)
        unwired = sorted(ep for ep in endpoints if ep not in web_js)
        self.assertEqual(unwired, [], f"Unwired v2 endpoints found: {unwired}")

    def test_assistant_and_legacy_menus_removed_from_index(self) -> None:
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("assistant.js", html)
        self.assertNotIn("desk.js", html)
        self.assertNotIn("assistant-drawer", html)
        nav_buttons = re.findall(r'<button data-page="([^"]+)"', html)
        self.assertEqual(nav_buttons, ["control", "results", "followup", "closing", "settings"])

    def test_v2_http_chain_and_backup_endpoints(self) -> None:
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / "faza.sqlite3"
            server = create_server(0, db)
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{server.server_port}"
                self.assertEqual(urlopen(base + "/v2_ui.js", timeout=5).status, 200)
                cfg = json.loads(urlopen(base + "/api/config", timeout=5).read())

                def post(ep: str, body: dict) -> dict:
                    req = Request(
                        base + "/api/" + ep,
                        data=json.dumps(body).encode(),
                        headers={"Content-Type": "application/json", "X-Kontrol-Token": cfg["token"]},
                    )
                    return json.loads(urlopen(req, timeout=5).read())

                chain = post("v2/verify-chain", {})
                self.assertTrue(chain["valid"])
                bak = post("v2/backup-v2", {})
                self.assertEqual(bak["version"], 2)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
