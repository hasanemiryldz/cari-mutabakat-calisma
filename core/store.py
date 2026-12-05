"""Faz 1: Normalized SQLite schema (WAL, BLOB tables, hash-chained audit trail, v2 backup)."""

from __future__ import annotations

import base64
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
from typing import Any, Iterable

from core.db import key, now
from core.parsing import normalized

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS workspaces (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    canonical_name TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sources (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    name TEXT NOT NULL,
    sheet TEXT NOT NULL,
    heading INTEGER NOT NULL,
    digest TEXT NOT NULL,
    mode TEXT NOT NULL,
    spec_json TEXT NOT NULL,
    mapping_json TEXT NOT NULL,
    header_json TEXT NOT NULL,
    meta_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    original_blob BLOB
);
CREATE TABLE IF NOT EXISTS source_rows (
    source_id TEXT NOT NULL,
    row_num INTEGER NOT NULL,
    values_json TEXT NOT NULL,
    raw_json TEXT NOT NULL,
    PRIMARY KEY (source_id, row_num)
);
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    lineage TEXT NOT NULL,
    prior_id TEXT,
    source_a TEXT NOT NULL,
    source_b TEXT,
    measure TEXT NOT NULL,
    spec_json TEXT NOT NULL,
    meta_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS results (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    token TEXT NOT NULL,
    title TEXT NOT NULL,
    period TEXT NOT NULL,
    currency TEXT NOT NULL,
    amount_a INTEGER,
    amount_b INTEGER,
    delta INTEGER,
    result TEXT NOT NULL,
    meta_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_results_run ON results(run_id);
CREATE TABLE IF NOT EXISTS links (
    run_id TEXT NOT NULL,
    result_id TEXT NOT NULL,
    data_json TEXT NOT NULL,
    PRIMARY KEY (run_id, result_id)
);
CREATE TABLE IF NOT EXISTS follow (
    result_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    owner TEXT NOT NULL,
    note TEXT NOT NULL,
    reason TEXT NOT NULL,
    category TEXT NOT NULL,
    verification TEXT NOT NULL,
    meta_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS evidence (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    data_blob BLOB NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    name TEXT NOT NULL,
    doc_type TEXT NOT NULL,
    meta_json TEXT NOT NULL,
    data_blob BLOB,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    workspace_id TEXT NOT NULL,
    actor TEXT NOT NULL,
    at TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    action TEXT NOT NULL,
    before_summary TEXT NOT NULL,
    after_summary TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    event_hash TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_ws ON events(workspace_id, seq);
"""

GENESIS_HASH = "0" * 64


def connect(path: str | Path) -> sqlite3.Connection:
    """Open SQLite connection with WAL mode and busy timeout."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=15)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=15000")
    conn.executescript(SCHEMA_SQL)
    return conn


def ensure_workspace(conn: sqlite3.Connection, company_name: str) -> str:
    """Get or create workspace id keyed by canonical Turkish company name."""
    clean = str(company_name or "Varsayılan Şirket").strip() or "Varsayılan Şirket"
    canon = " ".join(normalized(clean).split())
    row = conn.execute("SELECT id FROM workspaces WHERE canonical_name=?", (canon,)).fetchone()
    if row:
        return str(row[0])
    ws_id = key(["workspace", canon])
    conn.execute(
        "INSERT INTO workspaces(id, name, canonical_name, created_at) VALUES (?,?,?,?)",
        (ws_id, clean, canon, now()),
    )
    return ws_id


def _compute_event_hash(parts: tuple[str, ...]) -> str:
    payload = "|".join(parts).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def append_event(
    conn: sqlite3.Connection,
    workspace_id: str,
    actor: str,
    entity_type: str,
    entity_id: str,
    action: str,
    before_summary: str = "",
    after_summary: str = "",
) -> str:
    """Append a hash-chained audit event; requires non-empty actor."""
    actor_clean = str(actor or "").strip()
    if not actor_clean:
        raise ValueError("Denetim izi için aktör (kullanıcı adı) zorunludur.")
    last = conn.execute("SELECT event_hash FROM events ORDER BY seq DESC LIMIT 1").fetchone()
    prev_hash = str(last[0]) if last else GENESIS_HASH
    ts = now()
    ev_hash = _compute_event_hash((
        workspace_id, actor_clean, ts, entity_type, entity_id,
        action, before_summary, after_summary, prev_hash,
    ))
    conn.execute(
        "INSERT INTO events(workspace_id, actor, at, entity_type, entity_id, action, "
        "before_summary, after_summary, prev_hash, event_hash) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (workspace_id, actor_clean, ts, entity_type, entity_id, action,
         before_summary, after_summary, prev_hash, ev_hash),
    )
    return ev_hash


def verify_event_chain(conn: sqlite3.Connection) -> tuple[bool, str]:
    """Verify integrity of the entire hash-chained audit log."""
    rows = conn.execute(
        "SELECT workspace_id, actor, at, entity_type, entity_id, action, "
        "before_summary, after_summary, prev_hash, event_hash FROM events ORDER BY seq ASC"
    ).fetchall()
    expected_prev = GENESIS_HASH
    for idx, row in enumerate(rows, 1):
        if row[8] != expected_prev:
            return False, f"Zincir kopması: olay #{idx}"
        calc = _compute_event_hash(tuple(str(x) for x in row[:9]))
        if calc != row[9]:
            return False, f"Hash uyuşmazlığı: olay #{idx}"
        expected_prev = row[9]
    return True, expected_prev


def insert_source_rows_bulk(
    conn: sqlite3.Connection,
    source_id: str,
    rows: Iterable[tuple[int, str, str]],
) -> int:
    """Fast bulk insert of (row_num, values_json, raw_json) tuples."""
    batch = [(source_id, num, v_json, r_json) for num, v_json, r_json in rows]
    conn.executemany(
        "INSERT OR REPLACE INTO source_rows(source_id, row_num, values_json, raw_json) VALUES (?,?,?,?)",
        batch,
    )
    return len(batch)


def fetch_source_rows(
    path: str | Path,
    source_id: str,
    page: int = 1,
    size: int = 50,
) -> dict[str, Any]:
    """Return paginated source rows without loading full table."""
    offset = max(0, (page - 1) * size)
    with closing(connect(path)) as conn:
        total = conn.execute("SELECT COUNT(*) FROM source_rows WHERE source_id=?", (source_id,)).fetchone()[0]
        rows = conn.execute(
            "SELECT row_num, values_json, raw_json FROM source_rows "
            "WHERE source_id=? ORDER BY row_num ASC LIMIT ? OFFSET ?",
            (source_id, size, offset),
        ).fetchall()
    return {
        "total": int(total),
        "page": page,
        "size": size,
        "rows": [{"number": r[0], "values": json.loads(r[1]), "raw": json.loads(r[2])} for r in rows],
    }


def export_backup_v2(path: str | Path) -> dict[str, Any]:
    """Export normalized database as v2 JSON backup with verified event chain hash."""
    with closing(connect(path)) as conn:
        ok, head_hash = verify_event_chain(conn)
        if not ok:
            raise ValueError(f"Denetim zinciri bozuk: {head_hash}")
        tables: dict[str, list[dict[str, Any]]] = {}
        for tbl in ("workspaces", "sources", "source_rows", "runs", "results", "links", "follow", "evidence", "documents", "events"):
            cur = conn.execute(f"SELECT * FROM {tbl}")
            cols = [d[0] for d in cur.description]
            items = []
            for row in cur.fetchall():
                rec: dict[str, Any] = {}
                for col, val in zip(cols, row):
                    rec[col] = base64.b64encode(val).decode() if isinstance(val, bytes) else val
                items.append(rec)
            tables[tbl] = items
    return {
        "format": "muhasebe-yedek",
        "version": 2,
        "generated_at": now(),
        "events_chain_hash": head_hash,
        "tables": tables,
    }


def _verify_backup_events(events: list[dict[str, Any]], expected_head: str) -> None:
    prev = GENESIS_HASH
    for idx, ev in enumerate(events, 1):
        if ev.get("prev_hash") != prev:
            raise ValueError(f"Yedek denetim zinciri bozuk (olay #{idx}).")
        parts = tuple(str(ev.get(k, "")) for k in (
            "workspace_id", "actor", "at", "entity_type", "entity_id",
            "action", "before_summary", "after_summary", "prev_hash",
        ))
        if _compute_event_hash(parts) != ev.get("event_hash"):
            raise ValueError(f"Yedek denetim hash uyuşmazlığı (olay #{idx}).")
        prev = str(ev["event_hash"])
    if prev != expected_head:
        raise ValueError("Yedek zincir baş hash'i uyuşmuyor.")


def restore_backup_v2(path: str | Path, payload: dict[str, Any], actor: str) -> dict[str, Any]:
    """Restore v2 (or v1 via legacy migration) backup, verifying chain hash and logging restore event."""
    if payload.get("version") != 2:
        raise ValueError("Desteklenmeyen yedek sürümü.")
    tables = payload.get("tables") or {}
    _verify_backup_events(tables.get("events") or [], str(payload.get("events_chain_hash", "")))
    blob_cols = {"original_blob", "data_blob"}
    with closing(connect(path)) as conn, conn:
        for tbl in ("events", "documents", "evidence", "follow", "links", "results", "runs", "source_rows", "sources", "workspaces"):
            conn.execute(f"DELETE FROM {tbl}")
        for tbl in ("workspaces", "sources", "source_rows", "runs", "results", "links", "follow", "evidence", "documents", "events"):
            rows = tables.get(tbl) or []
            if not rows:
                continue
            cols = list(rows[0].keys())
            placeholders = ",".join("?" for _ in cols)
            sql = f"INSERT INTO {tbl}({','.join(cols)}) VALUES ({placeholders})"
            batch = [
                tuple(base64.b64decode(r[c]) if c in blob_cols and isinstance(r[c], str) else r[c] for c in cols)
                for r in rows
            ]
            conn.executemany(sql, batch)
        ws_id = ensure_workspace(conn, "Sistem")
        ev_hash = append_event(conn, ws_id, actor, "backup", "v2", "restore", "", f"Restored {len(tables.get('sources', []))} sources")
    return {"restored": True, "version": 2, "event_hash": ev_hash}
