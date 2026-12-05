"""Reconciliation closing readiness check ('Mutabakat açısından hazır / hazır değil')."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any

from control import MATCH, SINGLE, STATUSES, TOLERANCE
from core.parsing import normalized
from reasons import build_run_index, classify_finding


def closing_readiness(
    state: dict[str, Any],
    company: str,
    period_end: str,
    *,
    today: date | None = None,
) -> dict[str, Any]:
    """Evaluate reconciliation readiness blockers and warnings separately without synthetic scores."""
    ref_today = (today or date.today()).isoformat()
    comp_norm = normalized(company)
    runs = [
        r for r in state.get("runs", {}).values()
        if normalized(r["spec"]["company"]) == comp_norm and r["spec"]["end"] == period_end
    ]
    blockers: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    open_by_cur: dict[str, int] = defaultdict(int)
    verified_fixes = 0
    justified_acceptances = 0
    missing_evidence_closed = 0
    open_findings = 0

    if not runs:
        blockers.append({
            "code": "no_run",
            "severity": "engelleyici",
            "detail": "Bu şirket ve dönem için mutabakat çalıştırması yok.",
        })
    else:
        run = runs[-1]
        if run.get("blocks") or not run["spec"].get("confirm"):
            blockers.append({
                "code": "unconfirmed_scope",
                "severity": "engelleyici",
                "detail": "Kapsam onaylanmamış veya kapsam engeli var.",
            })
        if run.get("issues_a") or run.get("issues_b"):
            blockers.append({
                "code": "quality_issues",
                "severity": "engelleyici",
                "detail": f"Sonucu etkileyebilecek sorunlu satırlar var (A:{len(run.get('issues_a', []))}, B:{len(run.get('issues_b', []))}).",
            })

        idx = build_run_index(state, run)
        follow_map = state.get("follow") or {}
        for f in run["results"]:
            if f["result"] in (MATCH, SINGLE):
                continue
            trk = follow_map.get(f["id"], {})
            is_verified = str(trk.get("verification", "")).startswith("Sonraki veride farkın kapandığı")
            if trk.get("corrected") and not is_verified:
                blockers.append({
                    "code": "unverified_fix",
                    "severity": "engelleyici",
                    "finding_id": f["id"],
                    "detail": f"{f['title']} ({f['token']}) düzeltme beyanı yeni ekstreyle doğrulanmadı.",
                })
            if trk.get("status") == STATUSES[-1]:
                if not trk.get("reason"):
                    blockers.append({
                        "code": "missing_close_reason",
                        "severity": "engelleyici",
                        "finding_id": f["id"],
                        "detail": f"{f['title']} ({f['token']}) gerekçe olmadan kapatılmış görünüyor.",
                    })
                    continue
                if is_verified:
                    verified_fixes += 1
                else:
                    justified_acceptances += 1
                    cat = trk.get("category") or "gerekçeli kabul"
                    warnings.append({
                        "code": "justified_acceptance",
                        "severity": "uyarı",
                        "finding_id": f["id"],
                        "detail": f"{f['title']} ({f['token']}) yeni ekstre doğrulaması yerine '{cat}' ile kapatıldı.",
                    })
                if not trk.get("evidence"):
                    missing_evidence_closed += 1
                    warnings.append({
                        "code": "missing_evidence",
                        "severity": "uyarı",
                        "finding_id": f["id"],
                        "detail": f"{f['title']} ({f['token']}) kapalı bulguda kanıt eki yok.",
                    })
                continue

            open_findings += 1
            open_by_cur[f["currency"]] += abs(f.get("delta") or 0)
            if f["result"] == TOLERANCE:
                warnings.append({
                    "code": "within_tolerance",
                    "severity": "uyarı",
                    "finding_id": f["id"],
                    "detail": f"{f['title']} ({f['token']}) tolerans içinde ancak kullanıcı tarafından kapatılmadı.",
                })
            reasons = classify_finding(state, run, f, run_index=idx)
            if not reasons or reasons[0]["code"] == "aciklanamadi":
                blockers.append({
                    "code": "unexplained",
                    "severity": "engelleyici",
                    "finding_id": f["id"],
                    "detail": f"{f['title']} ({f['currency']}) açıklanamayan bulgu.",
                })

        for cur, amt in sorted(open_by_cur.items()):
            if amt > 0:
                whole, cents = divmod(amt, 100)
                tl_str = f"{whole:,}".replace(",", ".") + f",{cents:02d} {cur}"
                blockers.append({
                    "code": "open_diff",
                    "severity": "engelleyici",
                    "detail": f"{cur} para biriminde {tl_str} açık mutabakat farkı var; incelenip kullanıcı kararıyla kapatılmalı.",
                })

    # Overdue counterparty packages (warnings, not blockers)
    for pkg in (state.get("packages") or {}).values():
        if normalized(pkg.get("company")) != comp_norm:
            continue
        if pkg.get("status") in ("oluşturuldu", "gönderildi"):
            due = str(pkg.get("due_date") or "")
            if due and ref_today > due:
                warnings.append({
                    "code": "overdue_package",
                    "severity": "uyarı",
                    "detail": f"Karşı taraf yanıtı gecikti: {pkg.get('title')} ({pkg.get('token')}), hedef tarih {due}.",
                })

    ready = len(blockers) == 0
    return {
        "company": company,
        "period_end": period_end,
        "ready": ready,
        "status": "Mutabakat açısından hazır" if ready else "Mutabakat açısından hazır değil",
        "scope_note": "Bu değerlendirme yalnızca mutabakat kayıtları içindir; resmî dönem kapanışı veya mevzuat uygunluğu iddiası değildir.",
        "blockers": blockers,
        "warnings": warnings,
        "open_diffs_by_currency": dict(sorted(open_by_cur.items())),
        "summary_counts": {
            "open_findings": open_findings,
            "verified_fixes": verified_fixes,
            "justified_acceptances": justified_acceptances,
            "missing_evidence_closed": missing_evidence_closed,
        },
    }
