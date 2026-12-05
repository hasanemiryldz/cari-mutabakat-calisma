"""Faz E6: Global search across invoices, VKN, title, and document numbers (FTS5 with LIKE parity)."""

from __future__ import annotations

from contextlib import closing
import sqlite3
from typing import Any

from core.parsing import normalized


def _collect_docs(state: dict[str, Any]) -> list[dict[str, str]]:
    docs: list[dict[str, str]] = []
    for inv in (state.get("einvoices") or {}).values():
        docs.append({
            "kind": "einvoice",
            "id": str(inv.get("id", "")),
            "invoice_no": str(inv.get("invoice_id", "")),
            "vkn": f"{inv.get('supplier_vkn', '')} {inv.get('customer_vkn', '')}".strip(),
            "title": str(inv.get("counterparty_title", "")),
            "document": str(inv.get("invoice_id", "")),
        })
    for sid, src in (state.get("sources") or {}).items():
        for r in src.get("rows") or []:
            v = r.get("values") or {}
            docs.append({
                "kind": "source_row",
                "id": f"{sid}:{r.get('number')}",
                "invoice_no": str(v.get("document") or ""),
                "vkn": str(v.get("tax_id") or ""),
                "title": str(v.get("title") or ""),
                "document": str(v.get("document") or v.get("voucher") or ""),
            })
    return docs


def search_like(state: dict[str, Any], query: str) -> list[dict[str, str]]:
    """Deterministic substring LIKE search across invoice_no, vkn, title, document."""
    q = normalized(query)
    if not q:
        return []
    hits = [
        d for d in _collect_docs(state)
        if q in normalized(f"{d['invoice_no']} {d['vkn']} {d['title']} {d['document']}")
    ]
    return sorted(hits, key=lambda x: (x["kind"], x["id"]))


def search_fts5(state: dict[str, Any], query: str) -> list[dict[str, str]]:
    """SQLite FTS5 trigram/unicode61 search with LIKE fallback guaranteeing identical results."""
    q = normalized(query)
    if not q:
        return []
    docs = _collect_docs(state)
    with closing(sqlite3.connect(":memory:")) as conn:
        try:
            conn.execute("CREATE VIRTUAL TABLE idx USING fts5(kind, id, invoice_no, vkn, title, document, body, tokenize='trigram')")
            use_fts = len(q) >= 3
        except sqlite3.OperationalError:
            use_fts = False
        if not use_fts:
            return search_like(state, query)
        conn.executemany(
            "INSERT INTO idx VALUES (?,?,?,?,?,?,?)",
            [(d["kind"], d["id"], d["invoice_no"], d["vkn"], d["title"], d["document"],
              normalized(f"{d['invoice_no']} {d['vkn']} {d['title']} {d['document']}")) for d in docs],
        )
        escaped = q.replace('"', '""')
        rows = conn.execute(
            "SELECT kind, id, invoice_no, vkn, title, document FROM idx WHERE body MATCH ?",
            (f'"{escaped}"',),
        ).fetchall()
    hits = [{"kind": r[0], "id": r[1], "invoice_no": r[2], "vkn": r[3], "title": r[4], "document": r[5]} for r in rows]
    return sorted(hits, key=lambda x: (x["kind"], x["id"]))


def global_search(state: dict[str, Any], query: str) -> dict[str, Any]:
    """Run global search using FTS5 when available, else LIKE."""
    hits = search_fts5(state, query)
    return {"query": query, "count": len(hits), "hits": hits[:100]}
