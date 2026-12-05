"""Measured storage and engine performance runner (Faz A1 & Faz F)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time

from core.store import (
    append_event,
    connect,
    ensure_workspace,
    fetch_source_rows,
    insert_source_rows_bulk,
)


def measure_storage() -> dict[str, float]:
    """Measure 2x50k bulk insert, paginated read, small write, and 4 concurrent writes."""
    with TemporaryDirectory() as tmp:
        db = Path(tmp) / "perf.sqlite3"
        with closing(connect(db)) as conn, conn:
            ws = ensure_workspace(conn, "Perf AŞ")

        v_json = json.dumps({"account": "0001", "debit": 10000, "credit": 0, "currency": "TRY"})
        r_json = json.dumps(["0001", "100,00", "0", "TRY"])

        t0 = time.perf_counter()
        with closing(connect(db)) as conn, conn:
            insert_source_rows_bulk(conn, "srcA", ((i, v_json, r_json) for i in range(1, 50001)))
            insert_source_rows_bulk(conn, "srcB", ((i, v_json, r_json) for i in range(1, 50001)))
        bulk_s = time.perf_counter() - t0

        t1 = time.perf_counter()
        fetch_source_rows(db, "srcA", page=10, size=50)
        read_ms = (time.perf_counter() - t1) * 1000

        t2 = time.perf_counter()
        with closing(connect(db)) as conn, conn:
            append_event(conn, ws, "u", "follow", "1", "update", "", "ok")
        write_ms = (time.perf_counter() - t2) * 1000

        def _w(idx: int) -> None:
            with closing(connect(db)) as conn, conn:
                append_event(conn, ws, f"u{idx}", "follow", str(idx), "update", "", "ok")

        t3 = time.perf_counter()
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(_w, range(4)))
        conc_ms = (time.perf_counter() - t3) * 1000

        return {
            "bulk_2x50k_s": round(bulk_s, 3),
            "read_ms": round(read_ms, 2),
            "write_ms": round(write_ms, 2),
            "concurrent_4_ms": round(conc_ms, 2),
        }


if __name__ == "__main__":
    print(json.dumps(measure_storage(), indent=2))
