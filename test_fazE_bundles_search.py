"""Faz E tests: bulk & closing ZIP SHA-256 manifest tamper detection, FTS5==LIKE parity, demo real-mode guard."""

from __future__ import annotations

import base64
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from urllib.request import Request, urlopen
from zipfile import ZipFile

from app import create_server
from bundles import INTEGRITY_NOTE, build_bulk_packages_zip, build_closing_bundle_zip, verify_bundle_manifest
from control import compare
from search_index import search_fts5, search_like
from sources import inspect as inspect_source

MAP = {"title": 0, "account": 1, "tax_id": 2, "date": 3, "document": 4, "debit": 5, "credit": 6, "currency": 7}


def _mk_csv(rows: list[list[str]]) -> dict:
    hdr = "Unvan;Cari kod;Vergi numarası;Kayıt tarihi;Belge numarası;Borç;Alacak;Para birimi\n"
    body = "\n".join(";".join(r) for r in rows) + "\n"
    return {
        "name": "e.csv", "data": base64.b64encode((hdr + body).encode("utf-8")).decode(),
        "heading": 1, "kind": "movement", "measure": "net", "date_field": "date",
        "mapping": MAP, "example": True,
    }


class FazEBundlesSearchTests(unittest.TestCase):
    def test_bulk_and_closing_zip_manifest_and_tamper_detection(self) -> None:
        state: dict = {"sources": {}, "runs": {}, "templates": {}, "follow": {}, "aliases": [], "evidence": {}}
        sa = inspect_source(state, _mk_csv([["Mavi AŞ", "0001", "1234567890", "10.10.2026", "ABC2026000000001", "900,00", "0", "TRY"]]), "import")["id"]
        sb = inspect_source(state, _mk_csv([["Mavi AŞ", "0001", "1234567890", "10.10.2026", "ABC2026000000001", "850,00", "0", "TRY"]]), "import")["id"]
        run = compare(state, {
            "company": "Demo", "a": sa, "b": sb, "start": "2026-10-01", "end": "2026-10-31",
            "a_start": "2026-10-01", "a_end": "2026-10-31", "b_start": "2026-10-01", "b_end": "2026-10-31",
            "bucket": "month", "group": "account", "sign": "debit", "opening": "none", "tolerance": "0", "confirm": True,
        })

        bulk_zip = build_bulk_packages_zip(state, run["id"], actor="hasan")
        ok, errs = verify_bundle_manifest(bulk_zip)
        self.assertTrue(ok, errs)

        close_zip = build_closing_bundle_zip(state, "Demo", "2026-10-31", chain_head="abc123")
        ok2, errs2 = verify_bundle_manifest(close_zip)
        self.assertTrue(ok2, errs2)
        with ZipFile(BytesIO(close_zip), "r") as zf:
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            self.assertEqual(manifest["note"], INTEGRITY_NOTE)

        # Tamper 1 byte inside closing ZIP -> manifest check MUST fail!
        tampered_buf = BytesIO()
        with ZipFile(BytesIO(close_zip), "r") as zin, ZipFile(tampered_buf, "w") as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename == "kapanis-durumu.json":
                    data = data + b" "
                zout.writestr(item, data)
        ok_bad, errs_bad = verify_bundle_manifest(tampered_buf.getvalue())
        self.assertFalse(ok_bad)
        self.assertTrue(any("kapanis-durumu.json" in e for e in errs_bad))

    def test_fts5_and_like_search_parity(self) -> None:
        state: dict = {
            "einvoices": {"e1": {"id": "e1", "invoice_id": "ABC2026000000123", "supplier_vkn": "1234567890", "customer_vkn": "9900000001", "counterparty_title": "Mavi AŞ"}},
            "sources": {"s1": {"rows": [{"number": 2, "values": {"document": "ABC2026000000123", "tax_id": "1234567890", "title": "Mavi AŞ"}}]}},
        }
        for q in ("ABC2026", "1234567890", "mavi", "000000123"):
            self.assertEqual(search_fts5(state, q), search_like(state, q))

    def test_demo_walkthrough_hidden_in_real_data_mode_http(self) -> None:
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / "real.sqlite3"
            server = create_server(0, db)
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{server.server_port}/api/"
                cfg = json.loads(urlopen(base + "config", timeout=5).read())

                def post(ep: str, body: dict) -> dict:
                    req = Request(
                        base + ep, data=json.dumps(body).encode(),
                        headers={"Content-Type": "application/json", "X-Kontrol-Token": cfg["token"]},
                    )
                    return json.loads(urlopen(req, timeout=5).read())

                # Import a real-data source (example=False) -> demo walkthrough disabled!
                real_csv = {**_mk_csv([["Gerçek AŞ", "01", "1234567890", "10.10.2026", "F1", "100,00", "0", "TRY"]]), "example": False}
                post("import", real_csv)
                walk = post("v2/demo-walkthrough", {})
                self.assertTrue(walk.get("disabled_in_real_mode"))
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
