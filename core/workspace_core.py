"""Core workspace helpers decoupled from removed legacy modules."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from core.db import now

CORE_KEYS = {"sources", "runs", "templates", "follow", "aliases", "evidence"}


def workspace_mode(state: dict[str, Any]) -> str | None:
    """Return active workspace data mode ('Örnek veri' / 'Gerçek veri') without legacy dependencies."""
    if state.get("data_mode"):
        return str(state["data_mode"])
    for src in (state.get("sources") or {}).values():
        if src.get("mode"):
            return str(src["mode"])
    return None


def verify_mode(state: dict[str, Any], requested: str) -> str:
    """Enforce strict separation between fictional demo data and real user data."""
    observed = [s["mode"] for s in (state.get("sources") or {}).values() if s.get("mode")]
    if state.get("data_mode"):
        observed.append(str(state["data_mode"]))
    if observed and any(m != requested for m in observed):
        raise ValueError("Kurgusal örnek ve gerçek kayıtlar için ayrı çalışma alanları kullanın.")
    return requested


def log_audit_event(
    state: dict[str, Any],
    actor: str,
    entity: str,
    entity_id: str,
    action: str,
    *,
    version: str = "",
    detail: str = "",
) -> dict[str, Any]:
    """Append a hash-chained audit event with actor, timestamp, entity, action, and version."""
    log = state.setdefault("audit_log", [])
    prev_hash = log[-1]["hash"] if log else "GENESIS"
    entry = {
        "at": now(),
        "actor": str(actor or "kullanici").strip() or "kullanici",
        "entity": str(entity),
        "entity_id": str(entity_id),
        "action": str(action),
        "version": str(version),
        "detail": str(detail),
        "prev_hash": prev_hash,
    }
    payload = json.dumps(entry, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    entry["hash"] = hashlib.sha256(payload).hexdigest()
    log.append(entry)
    return entry


def verify_audit_log(state: dict[str, Any]) -> dict[str, Any]:
    """Verify hash-chain integrity of in-state audit_log (integrity check, not legal signature)."""
    log = state.get("audit_log") or []
    prev = "GENESIS"
    for idx, item in enumerate(log):
        if item.get("prev_hash") != prev:
            return {"valid": False, "count": len(log), "broken_at": idx, "head_hash": prev}
        body = {k: v for k, v in item.items() if k != "hash"}
        expected = hashlib.sha256(
            json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        if item.get("hash") != expected:
            return {"valid": False, "count": len(log), "broken_at": idx, "head_hash": prev}
        prev = expected
    return {"valid": True, "count": len(log), "broken_at": None, "head_hash": prev}


def backup(state: dict[str, Any]) -> dict[str, Any]:
    """Create a SHA-256 verified JSON backup of the workspace."""
    payload = json.dumps(state, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return {
        "format": "muhasebe-calisma-alani",
        "version": 1,
        "digest": hashlib.sha256(payload).hexdigest(),
        "state": state,
    }


def restore(state: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    """Restore workspace from a verified JSON backup (preserves core records, tolerates legacy keys)."""
    if not body.get("confirmed"):
        raise ValueError("Mevcut çalışma alanının yerini yedeğin alacağını açıkça onaylayın.")
    archive = body.get("backup") or {}
    restored = archive.get("state")
    if archive.get("format") != "muhasebe-calisma-alani" or archive.get("version") != 1 or not isinstance(restored, dict):
        raise ValueError("Geçerli bir çalışma alanı yedeği seçin.")
    if not CORE_KEYS <= restored.keys() or any(
        not isinstance(restored[k], list if k == "aliases" else dict) for k in CORE_KEYS
    ):
        raise ValueError("Yedeğin çekirdek kayıt yapısı eksik.")
    if backup(restored)["digest"] != archive.get("digest"):
        raise ValueError("Yedek bütünlük kontrolü başarısız.")
    state.clear()
    state.update(restored)
    return {
        "sources": len(state["sources"]),
        "runs": len(state["runs"]),
        "templates": len(state["templates"]),
        "aliases": len(state["aliases"]),
        "follow": len(state["follow"]),
    }


def delete_source(state: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    """Preview or execute irreversible deletion of a working source and its dependent active records."""
    source_id = str(body.get("id") or "").strip()
    src = (state.get("sources") or {}).get(source_id)
    if not src:
        raise ValueError("Silinecek kaynak bulunamadı.")

    affected_runs = [rid for rid, r in (state.get("runs") or {}).items() if r.get("a") == source_id or r.get("b") == source_id]
    affected_finding_ids = {
        row["id"]
        for rid in affected_runs
        for row in state["runs"][rid].get("results", [])
    }
    affected_follows = [fid for fid in (state.get("follow") or {}) if fid in affected_finding_ids]
    affected_evidence = [
        eid
        for fid in affected_follows
        for eid in (state["follow"][fid].get("evidence") or [])
        if eid in (state.get("evidence") or {})
    ]
    affected_packages = [
        pid for pid, p in (state.get("packages") or {}).items() if p.get("run_id") in affected_runs
    ]
    scope = {
        "source_id": source_id,
        "source_name": src["name"],
        "runs": len(affected_runs),
        "followups": len(affected_follows),
        "evidence": len(affected_evidence),
        "packages": len(affected_packages),
        "note": "Bu işlem yalnızca aktif çalışma alanındaki kayıtları ve yönetilen ekleri siler; dışa aktarılmış dosyalar ve bağımsız yedekler etkilenmez.",
    }
    if not body.get("confirmed"):
        return {"deleted": False, "preview": scope}

    del state["sources"][source_id]
    for rid in affected_runs:
        state["runs"].pop(rid, None)
    for fid in affected_follows:
        state["follow"].pop(fid, None)
    for eid in affected_evidence:
        state["evidence"].pop(eid, None)
    for pid in affected_packages:
        (state.get("packages") or {}).pop(pid, None)

    # Also remove any derived cleaned sources referencing this source
    for cid in [k for k, v in (state.get("cleaned_sources") or {}).items() if v.get("source_id") == source_id]:
        state["cleaned_sources"].pop(cid, None)

    log_audit_event(
        state,
        body.get("actor", "kullanici"),
        "source",
        source_id,
        "silindi",
        detail=f"Kaynak '{src['name']}' ve ilişkili {len(affected_runs)} çalıştırma silindi.",
    )
    return {"deleted": True, "scope": scope}
