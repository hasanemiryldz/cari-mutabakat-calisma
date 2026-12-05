"""Faz 1: Idempotent migration from legacy single-JSON-blob 'pilot' table to normalized schema."""

from __future__ import annotations

import base64
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from typing import Any

from core.db import backup_database, now
from core.parsing import fingerprint
from core.store import append_event, connect, ensure_workspace, insert_source_rows_bulk


def _load_legacy_blob(conn: sqlite3.Connection) -> dict[str, Any] | None:
    has_pilot = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='pilot'"
    ).fetchone()
    if not has_pilot:
        return None
    row = conn.execute("SELECT content FROM pilot WHERE id=1").fetchone()
    if not row:
        return None
    try:
        data = json.loads(row[0])
    except json.JSONDecodeError as exc:
        raise ValueError("Eski pilot veritabanı JSON verisi bozuk.") from exc
    if not isinstance(data, dict):
        raise ValueError("Eski pilot veritabanı biçimi geçersiz.")
    return data


def _migrate_sources(conn: sqlite3.Connection, ws_id: str, sources: dict[str, Any]) -> tuple[int, int]:
    src_count, row_count = 0, 0
    for sid, src in sources.items():
        raw_blob = base64.b64decode(src["content"]) if src.get("content") else None
        meta = {"excluded": src.get("excluded", []), "issues": src.get("issues", []), "currencies": src.get("currencies", [])}
        conn.execute(
            "INSERT OR REPLACE INTO sources(id, workspace_id, name, sheet, heading, digest, mode, "
            "spec_json, mapping_json, header_json, meta_json, created_at, original_blob) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                sid, ws_id, src["name"], src.get("sheet", ""), int(src.get("heading", 1)),
                src.get("digest", ""), src.get("mode", ""), json.dumps(src.get("spec", {}), ensure_ascii=False),
                json.dumps(src.get("mapping", {}), ensure_ascii=False), json.dumps(src.get("header", []), ensure_ascii=False),
                json.dumps(meta, ensure_ascii=False), src.get("at", now()), raw_blob,
            ),
        )
        rows = [
            (int(r["number"]), json.dumps(r["values"], ensure_ascii=False), json.dumps(r.get("raw", []), ensure_ascii=False))
            for r in src.get("rows", [])
        ]
        row_count += insert_source_rows_bulk(conn, sid, rows)
        src_count += 1
    return src_count, row_count


def _migrate_runs_and_results(conn: sqlite3.Connection, runs: dict[str, Any]) -> tuple[int, int]:
    run_count, res_count = 0, 0
    for rid, run in runs.items():
        ws_id = ensure_workspace(conn, run.get("spec", {}).get("company", "Varsayılan Şirket"))
        meta = {
            "blocks": run.get("blocks", []), "excluded_a": run.get("excluded_a", 0),
            "excluded_b": run.get("excluded_b", 0), "aliases": run.get("aliases", {}),
        }
        conn.execute(
            "INSERT OR REPLACE INTO runs(id, workspace_id, lineage, prior_id, source_a, source_b, "
            "measure, spec_json, meta_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                rid, ws_id, run.get("lineage", ""), run.get("prior"), run.get("a", ""), run.get("b"),
                run.get("measure", ""), json.dumps(run.get("spec", {}), ensure_ascii=False),
                json.dumps(meta, ensure_ascii=False), run.get("at", now()),
            ),
        )
        res_batch = [
            (
                r["id"], rid, r["token"], r["title"], r["period"], r["currency"],
                r.get("a"), r.get("b"), r.get("delta"), r["result"],
                json.dumps({"rows_a": r.get("rows_a", []), "rows_b": r.get("rows_b", []), "reason": r.get("reason", "")}, ensure_ascii=False),
            )
            for r in run.get("results", [])
        ]
        conn.executemany(
            "INSERT OR REPLACE INTO results(id, run_id, token, title, period, currency, "
            "amount_a, amount_b, delta, result, meta_json) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            res_batch,
        )
        link_batch = [(rid, fid, json.dumps(items, ensure_ascii=False)) for fid, items in (run.get("links") or {}).items()]
        conn.executemany("INSERT OR REPLACE INTO links(run_id, result_id, data_json) VALUES (?,?,?)", link_batch)
        run_count += 1
        res_count += len(res_batch)
    return run_count, res_count


def _migrate_follow_and_blobs(conn: sqlite3.Connection, ws_id: str, legacy: dict[str, Any]) -> tuple[int, int, int]:
    f_count, e_count, d_count = 0, 0, 0
    for fid, trk in (legacy.get("follow") or {}).items():
        conn.execute(
            "INSERT OR REPLACE INTO follow(result_id, status, owner, note, reason, category, "
            "verification, meta_json, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (
                fid, trk.get("status", ""), trk.get("owner", ""), trk.get("note", ""),
                trk.get("reason", ""), trk.get("category", ""), trk.get("verification", ""),
                json.dumps({"history": trk.get("history", []), "evidence": trk.get("evidence", [])}, ensure_ascii=False),
                now(),
            ),
        )
        f_count += 1
    for eid, ev in (legacy.get("evidence") or {}).items():
        blob = base64.b64decode(ev["data"]) if ev.get("data") else b""
        conn.execute(
            "INSERT OR REPLACE INTO evidence(id, name, sha256, data_blob, created_at) VALUES (?,?,?,?,?)",
            (eid, ev.get("name", ""), fingerprint(blob), blob, now()),
        )
        e_count += 1
    for did, doc in ((legacy.get("desk") or {}).get("documents") or {}).items():
        blob = base64.b64decode(doc["content"]) if doc.get("content") else None
        meta = {k: v for k, v in doc.items() if k != "content"}
        conn.execute(
            "INSERT OR REPLACE INTO documents(id, workspace_id, name, doc_type, meta_json, data_blob, created_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (did, ws_id, doc.get("name", ""), doc.get("type", ""), json.dumps(meta, ensure_ascii=False), blob, doc.get("at", now())),
        )
        d_count += 1
    return f_count, e_count, d_count


def migrate_legacy_db(path: str | Path, actor: str = "sistem-göç") -> dict[str, Any]:
    """Idempotently migrate legacy 'pilot' JSON blob into normalized tables after taking a backup."""
    backup_database(path)
    with closing(connect(path)) as conn, conn:
        legacy = _load_legacy_blob(conn)
        if legacy is None:
            return {"migrated": False, "reason": "Eski pilot tablosu bulunamadı."}
        default_ws = ensure_workspace(conn, "Varsayılan Şirket")
        src_n, row_n = _migrate_sources(conn, default_ws, legacy.get("sources") or {})
        run_n, res_n = _migrate_runs_and_results(conn, legacy.get("runs") or {})
        fol_n, ev_n, doc_n = _migrate_follow_and_blobs(conn, default_ws, legacy)
        summary = f"sources={src_n}, rows={row_n}, runs={run_n}, results={res_n}, follow={fol_n}, evidence={ev_n}, docs={doc_n}"
        ev_hash = append_event(conn, default_ws, actor, "database", "legacy", "migrate", "", summary)
    return {
        "migrated": True,
        "sources": src_n,
        "rows": row_n,
        "runs": run_n,
        "results": res_n,
        "follow": fol_n,
        "evidence": ev_n,
        "documents": doc_n,
        "event_hash": ev_hash,
    }
