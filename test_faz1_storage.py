"""Faz 1 tests: normalized schema, migration idempotency, hash-chained audit, concurrency, and perf budgets."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import time
import unittest

from core.db import transaction
from core.store import (
    append_event,
    connect,
    ensure_workspace,
    export_backup_v2,
    fetch_source_rows,
    insert_source_rows_bulk,
    restore_backup_v2,
    verify_event_chain,
)
from migrate_legacy import migrate_legacy_db


class Faz1StorageTests(unittest.TestCase):
    def test_legacy_migration_is_idempotent_and_rejects_corrupt_blob(self) -> None:
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / "legacy.sqlite3"
            def seed(state: dict) -> None:
                state["sources"]["s1"] = {
                    "id": "s1", "name": "a.csv", "sheet": "CSV", "heading": 1, "digest": "abc",
                    "mode": "Örnek veri", "spec": {"kind": "movement"}, "mapping": {"title": 0},
                    "header": ["Unvan"], "rows": [{"number": 2, "values": {"title": "Mavi AŞ"}, "raw": ["Mavi AŞ"]}],
                }
                state["runs"]["r1"] = {
                    "id": "r1", "lineage": "lin", "a": "s1", "measure": "net",
                    "spec": {"company": "Örnek Şirket", "start": "2026-10-01", "end": "2026-10-31"},
                    "results": [{"id": "f1", "token": "mavi aş", "title": "Mavi AŞ", "period": "2026-10-31",
                                 "currency": "TRY", "a": 1000, "b": 500, "delta": 500, "result": "Tutar farkı"}],
                    "links": {},
                }
            transaction(db, seed, write=True)
            first = migrate_legacy_db(db, actor="hasan")
            second = migrate_legacy_db(db, actor="hasan")
            self.assertTrue(first["migrated"] and second["migrated"])
            self.assertEqual(first["sources"], 1)
            self.assertEqual(first["results"], 1)
            page = fetch_source_rows(db, "s1", page=1, size=10)
            self.assertEqual(page["total"], 1)

            bad_db = Path(tmp) / "corrupt.sqlite3"
            with closing(sqlite3.connect(bad_db)) as conn, conn:
                conn.execute("CREATE TABLE pilot (id INTEGER PRIMARY KEY, content TEXT NOT NULL)")
                conn.execute("INSERT INTO pilot VALUES (1, '{corrupt json')")
            with self.assertRaises(ValueError):
                migrate_legacy_db(bad_db, actor="hasan")

    def test_audit_chain_actor_required_and_backup_v2_tamper_rejected(self) -> None:
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / "audit.sqlite3"
            with closing(connect(db)) as conn, conn:
                ws1 = ensure_workspace(conn, "Örnek Şirket")
                ws2 = ensure_workspace(conn, "  örnek   şirket ")
                self.assertEqual(ws1, ws2)
                with self.assertRaises(ValueError):
                    append_event(conn, ws1, "", "run", "r1", "create")
                append_event(conn, ws1, "ayse", "run", "r1", "create", "", "created")
                append_event(conn, ws1, "ayse", "follow", "f1", "update", "open", "closed")
                ok, _ = verify_event_chain(conn)
                self.assertTrue(ok)

            bak = export_backup_v2(db)
            self.assertEqual(bak["version"], 2)
            tampered = json.loads(json.dumps(bak))
            tampered["tables"]["events"][0]["after_summary"] = "TAMPERED"
            with self.assertRaises(ValueError):
                restore_backup_v2(Path(tmp) / "restored_bad.sqlite3", tampered, actor="admin")

            restored_db = Path(tmp) / "restored_ok.sqlite3"
            res = restore_backup_v2(restored_db, bak, actor="admin")
            self.assertTrue(res["restored"])
            with closing(connect(restored_db)) as conn:
                ok, _ = verify_event_chain(conn)
                self.assertTrue(ok)
                count = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
                self.assertEqual(count, 3)

    def test_concurrent_writes_and_performance_budgets(self) -> None:
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / "perf.sqlite3"
            with closing(connect(db)) as conn, conn:
                ws = ensure_workspace(conn, "Perf AŞ")

            # 4 concurrent writes <= 400ms
            def write_one(i: int) -> None:
                with closing(connect(db)) as conn, conn:
                    append_event(conn, ws, f"user-{i}", "follow", f"f-{i}", "update", "", f"v{i}")

            t0 = time.perf_counter()
            with ThreadPoolExecutor(max_workers=4) as pool:
                list(pool.map(write_one, range(4)))
            conc_ms = (time.perf_counter() - t0) * 1000
            self.assertLess(conc_ms, 400.0)

            # 2 x 50,000 rows bulk insert <= 3.0s
            v_str = '{"account":"0001","debit":10000,"credit":0,"currency":"TRY"}'
            r_str = '["0001","100,00","0","TRY"]'
            t1 = time.perf_counter()
            with closing(connect(db)) as conn, conn:
                insert_source_rows_bulk(conn, "srcA", ((i, v_str, r_str) for i in range(1, 50001)))
                insert_source_rows_bulk(conn, "srcB", ((i, v_str, r_str) for i in range(1, 50001)))
            bulk_sec = time.perf_counter() - t1
            self.assertLess(bulk_sec, 3.0)

            # Read-only paginated fetch <= 100ms
            t2 = time.perf_counter()
            page = fetch_source_rows(db, "srcA", page=10, size=50)
            read_ms = (time.perf_counter() - t2) * 1000
            self.assertEqual(page["total"], 50000)
            self.assertLess(read_ms, 100.0)

            # Small write <= 50ms
            t3 = time.perf_counter()
            with closing(connect(db)) as conn, conn:
                append_event(conn, ws, "ayse", "follow", "f99", "close", "", "ok")
            small_ms = (time.perf_counter() - t3) * 1000
            self.assertLess(small_ms, 50.0)


if __name__ == "__main__":
    unittest.main()
