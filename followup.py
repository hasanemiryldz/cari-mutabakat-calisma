"""Faz 7: Overdue followups, escalation queue, and counterparty statistics (n < 5 guard)."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any

from core.db import now
from core.parsing import normalized


def _days_between(iso_start: str, ref_today: date) -> int:
    try:
        return max(0, (ref_today - date.fromisoformat(iso_start[:10])).days)
    except (TypeError, ValueError):
        return 0


def overdue_and_escalation(
    state: dict[str, Any],
    *,
    today: date | None = None,
    overdue_threshold_days: int = 7,
) -> dict[str, Any]:
    """List overdue packages/requests with reminder drafts and separate escalation queue past due_date."""
    ref = today or date.today()
    overdue: list[dict[str, Any]] = []
    escalation: list[dict[str, Any]] = []

    for pkg in (state.get("packages") or {}).values():
        if pkg.get("status") == "mutabık":
            continue
        age = _days_between(pkg.get("created_at", ""), ref)
        due = str(pkg.get("due_date") or "").strip()
        past_due = bool(due and ref.isoformat() > due)
        item = {
            "package_id": pkg["id"],
            "token": pkg["token"],
            "title": pkg["title"],
            "currency": pkg["currency"],
            "age_days": age,
            "last_activity_at": pkg.get("last_activity_at", ""),
            "due_date": due,
            "reminder_text": (
                f"Hatırlatma: Sayın {pkg['title']}, {pkg['created_at'][:10]} tarihinde iletilen "
                f"cari mutabakat paketine dönüşünüzü rica ederiz."
            ),
        }
        if past_due:
            escalation.append({**item, "label": "eskalasyon gerekli"})
        elif age >= overdue_threshold_days:
            overdue.append(item)
    return {"as_of": ref.isoformat(), "overdue": overdue, "escalation_required": escalation}


def log_reminder_event(state: dict[str, Any], package_id: str, actor: str) -> dict[str, Any]:
    """Record a reminder audit event for a counterparty package."""
    pkg = (state.get("packages") or {}).get(package_id)
    if not pkg:
        raise ValueError("Paket bulunamadı.")
    ts = now()
    pkg["last_activity_at"] = ts
    ev = {"at": ts, "actor": actor, "package_id": package_id, "action": "hatırlatma"}
    state.setdefault("package_events", []).append(ev)
    return ev


def counterparty_stats(state: dict[str, Any], token: str) -> dict[str, Any]:
    """Compute per-currency stats strictly from recorded packages; return 'yetersiz veri' when n < 5."""
    tok_norm = normalized(token)
    by_cur: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for pkg in (state.get("packages") or {}).values():
        if normalized(pkg.get("token")) == tok_norm:
            by_cur[pkg["currency"]].append(pkg)

    out: dict[str, Any] = {}
    for cur, items in sorted(by_cur.items()):
        n = len(items)
        remaining = sum(abs(p.get("expected_delta_kurus") or 0) for p in items if p.get("status") != "mutabık")
        if n < 5:
            out[cur] = {
                "request_count": n,
                "status": "yetersiz veri",
                "acceptance_rate": None,
                "avg_resolution_days": None,
                "remaining_kurus": remaining,
            }
            continue
        accepted = [p for p in items if p.get("status") == "mutabık"]
        durations = [
            _days_between(p["created_at"], date.fromisoformat(p["last_activity_at"][:10]))
            for p in accepted if p.get("last_activity_at")
        ]
        out[cur] = {
            "request_count": n,
            "status": "yeterli veri",
            "acceptance_rate": round(len(accepted) / n, 4),
            "avg_resolution_days": round(sum(durations) / len(durations), 2) if durations else None,
            "remaining_kurus": remaining,
        }
    return {"token": token, "by_currency": out}
