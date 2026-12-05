"""Core SQLite helpers: timestamps, deterministic keys, safe backups, and legacy transaction wrapper."""

from __future__ import annotations

from contextlib import closing
from datetime import datetime
import hashlib
import json
from pathlib import Path
import sqlite3
from typing import Any, Callable, TypeVar
from uuid import uuid4

T = TypeVar("T")


def now() -> str:
    """Return local timezone-aware ISO-8601 timestamp (seconds precision)."""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def key(value: Any) -> str:
    """Return deterministic 24-hex-char SHA-256 prefix for JSON-serializable data."""
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:24]


def backup_database(path: str | Path, keep: int = 7) -> Path | None:
    """Take a consistent SQLite backup if modified since last backup and prune old copies."""
    if keep < 1:
        raise ValueError("En az bir yedek kopyası saklanmalıdır.")
    source = Path(path)
    if not source.exists():
        return None
    folder = source.parent / "yedekler"
    copies = sorted(folder.glob(source.stem + "-*.sqlite3"))
    if copies and copies[-1].stat().st_mtime >= source.stat().st_mtime:
        return None
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    target = folder / f"{source.stem}-{stamp}.sqlite3"
    temporary = folder / f".{source.stem}-{uuid4().hex}.partial"
    try:
        with closing(sqlite3.connect(source)) as origin, closing(sqlite3.connect(temporary)) as copy:
            origin.backup(copy)
            if copy.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise sqlite3.DatabaseError("Yedek bütünlük kontrolü başarısız.")
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    for old in sorted(folder.glob(source.stem + "-*.sqlite3"))[:-keep]:
        old.unlink()
    return target


def transaction(path: str | Path, action: Callable[[dict[str, Any]], T], write: bool = False) -> T:
    """Execute action against legacy JSON-state pilot table (backward-compatible entrypoint)."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=15)) as connection, connection:
        connection.execute("CREATE TABLE IF NOT EXISTS pilot (id INTEGER PRIMARY KEY, content TEXT NOT NULL)")
        if write:
            connection.execute("BEGIN IMMEDIATE")
        record = connection.execute("SELECT content FROM pilot WHERE id=1").fetchone()
        state: dict[str, Any] = json.loads(record[0]) if record else {
            "sources": {}, "runs": {}, "templates": {}, "follow": {}, "aliases": [], "evidence": {},
        }
        result = action(state)
        if write:
            connection.execute("INSERT OR REPLACE INTO pilot VALUES (1,?)", (json.dumps(state, ensure_ascii=False),))
        return result
