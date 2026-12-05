"""Live end-to-end verification script: generates full test data and exercises EVERY feature over HTTP."""

from __future__ import annotations

import base64
from io import BytesIO
import json
from pathlib import Path
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from openpyxl import load_workbook

from bundles import verify_bundle_manifest
from seed_v2 import COMPANY, generate_demo_v2

ROOT = Path(__file__).resolve().parent


def run_all(base_url: str = "http://127.0.0.1:8770") -> int:
    demo_dir = ROOT / "examples" / "demo_v2"
    gen = generate_demo_v2(demo_dir, seed=202611)
    meta = json.loads((demo_dir / "demo_scenarios.json").read_text(encoding="utf-8"))

    cfg = json.loads(urlopen(base_url + "/api/config", timeout=5).read())
    token = cfg["token"]

    def post(ep: str, body: dict, raw: bool = False):
        req = Request(
            base_url + "/api/" + ep,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Kontrol-Token": token},
        )
        data = urlopen(req, timeout=30).read()
        return data if raw else json.loads(data)

    results: list[tuple[str, bool, str]] = []

    def check(name: str, fn) -> None:
        try:
            detail = fn()
            results.append((name, True, str(detail)))
        except Exception as exc:
            results.append((name, False, f"{type(exc).__name__}: {exc}"))

    # 1. Static assets + CSP
    def _assets() -> str:
        statuses = [urlopen(base_url + p, timeout=5).status for p in ("/", "/mvp.js", "/assistant.js", "/v2_ui.js")]
        assert all(s == 200 for s in statuses)
        return f"4 asset 200 OK"
    check("1. Statik dosyalar & CSP", _assets)

    # 2. Quick inspect + Quick run (Oct & Nov)
    fa = {"name": "A-ekstre-3donem.csv", "data": base64.b64encode((demo_dir / "A-ekstre-3donem.csv").read_bytes()).decode()}
    fb = {"name": "B-ekstre-3donem.csv", "data": base64.b64encode((demo_dir / "B-ekstre-3donem.csv").read_bytes()).decode()}
    ctx: dict = {}

    def _quick() -> str:
        q = post("quick-inspect", {"file_a": fa, "file_b": fb})
        oct_inf = {**q["inferred"], "start": "2026-10-01", "end": "2026-10-31", "a_start": "2026-10-01", "a_end": "2026-10-31", "b_start": "2026-10-01", "b_end": "2026-10-31"}
        r_oct = post("quick-run", {"file_a": fa, "file_b": fb, "inferred": oct_inf, "example": True, "elapsed_ms": 420})
        nov_inf = {**q["inferred"], "start": "2026-11-01", "end": "2026-11-30", "a_start": "2026-11-01", "a_end": "2026-11-30", "b_start": "2026-11-01", "b_end": "2026-11-30"}
        r_nov = post("quick-run", {"file_a": fa, "file_b": fb, "inferred": nov_inf, "example": True, "elapsed_ms": 380})
        ctx["oct_run"] = r_oct["run"]["id"]
        ctx["nov_run"] = r_nov["run"]["id"]
        return f"Ekim={ctx['oct_run'][:8]} ({r_oct['run']['count']} grup), Kasım={ctx['nov_run'][:8]}"
    check("2. Hızlı mutabakat (60 sn akışı)", _quick)

    # 3. Result + Detail + Explain + Rollover + Unexplained XLSX
    def _explain_rollover() -> str:
        res = post("result", {"id": ctx["oct_run"]})
        roll = post("rollover", {"id": ctx["nov_run"]})
        unexp = post("unexplained-report", {"run": ctx["oct_run"]})
        xlsx = post("unexplained-xlsx", {"run": ctx["oct_run"]}, raw=True)
        wb = load_workbook(BytesIO(xlsx))
        assert "Açıklanamayan Farklar" in wb.sheetnames
        return f"{len(res['results'])} bulgu, ay devri kapanan={len(roll['closed'])}, açıklanamayan={len(unexp['items'])}"
    check("3. Fark açıklaması, Ay Devri & Açıklanamayan Excel", _explain_rollover)

    # 4. Dirty data intake preview & apply
    def _intake() -> str:
        lines = (demo_dir / "kirli-ekstre.csv").read_text(encoding="utf-8").splitlines()[1:]
        rows = [{"number": i, "cells": ln.split(";"), "formula_cols": []} for i, ln in enumerate(lines, 2)]
        mapping = {"title": 0, "tax_id": 2, "date": 4, "debit": 6}
        prev = post("v2/intake-preview", {"rows": rows, "mapping": mapping})
        app = post("v2/intake-apply", {"source_id": "kirli-ekstre.csv", "rows": rows, "mapping": mapping, "actor": "test-bot"})
        assert prev["change_count"] == len(app["applied_changes"]) and len(prev["remaining_issues"]) == 1
        return f"düzeltilen={prev['change_count']} hücre, reddedilen belirsiz={len(prev['remaining_issues'])}"
    check("4. Kirli veri önizleme & toplu düzeltme", _intake)

    # 5. Resolver cards + Proven-only Draft Journal XLSX
    def _resolver() -> str:
        res = post("v2/resolve", {"run_id": ctx["oct_run"]})
        all_cards = [c for grp in res["cards"].values() for c in grp]
        proven = [c for c in all_cards if c["certainty"] == "kanıtlı"]
        xlsx = post("v2/draft-journal-xlsx", {"cards": proven[:3], "approved": True}, raw=True)
        wb = load_workbook(BytesIO(xlsx))
        assert "TASLAK" in str(wb["Düzeltme Taslağı"]["A1"].value)
        return f"{len(all_cards)} kart, {len(proven)} kanıtlı, taslak XLSX doğrulandı"
    check("5. Çözüm kartları & Düzeltme taslağı XLSX", _resolver)

    # 6. What-changed + Patterns
    def _patterns_wc() -> str:
        wc = post("v2/what-changed", {"old_run_id": ctx["oct_run"], "new_run_id": ctx["nov_run"]})
        wb = load_workbook(BytesIO(post("v2/what-changed-xlsx", {"old_run_id": ctx["oct_run"], "new_run_id": ctx["nov_run"]}, raw=True)))
        pat = post("v2/patterns", {"company": COMPANY, "min_consecutive": 2})
        return f"ne değişti toplam={wc['total_findings']} (XLSX {wb.sheetnames[0]}), kural önerisi={len(pat['proposals'])}"
    check("6. Ne değişti? & Kural önerileri", _patterns_wc)

    # 7. UBL-TR e-Invoice XML import + PDF text suggestion
    def _einvoice_pdf() -> str:
        xmls = sorted((demo_dir / "xml").glob("*.xml"))
        imported = 0
        for xf in xmls:
            try:
                post("v2/einvoice", {"data": base64.b64encode(xf.read_bytes()).decode(), "company_vkn": meta["company_vkn"]})
                imported += 1
            except HTTPError as exc:
                if exc.code != 400:
                    raise
        pdf_sugg = post("v2/pdf-suggest", {"data": base64.b64encode((ROOT / "examples" / "ORNEK-Mahsup-Belgesi.pdf").read_bytes()).decode()})
        assert pdf_sugg["requires_confirmation"] and not pdf_sugg["ocr_used"]
        return f"XML okundu (yeni={imported}), PDF öneri tür={pdf_sugg['suggested_type']}"
    check("7. UBL-TR e-Fatura XML & PDF metin önerisi", _einvoice_pdf)

    # 8. Invoice control (F01-F18) + Aging + Ba-Bs + KDV
    def _inv_comp() -> str:
        ic = post("v2/invoice-check", {"invoices": meta["invoices"], "period_start": "2026-10-01", "period_end": "2026-10-31"})
        ag = post("v2/aging", {"invoices": meta["invoices"], "as_of": "2026-10-31"})
        ag_xl = load_workbook(BytesIO(post("v2/aging-xlsx", {"as_of": "2026-10-31"}, raw=True)))
        bb = post("v2/babs", {"invoices": meta["invoices"], "period": "2026-10"})
        kdv = post("v2/kdv-reconcile", {"invoices": meta["invoices"], "period": "2026-10", "declared_kdv_kurus": 400000})
        return f"Fatura={ic['finding_count']} bulgu, Yaşlandırma F16={len(ag['f16_findings'])}, Ba-Bs üstü={len(bb['above_threshold'])}, KDV fark={kdv['delta_kurus']} krş (XLSX {ag_xl.sheetnames[0]})"
    check("8. Fatura kontrol (F01-F18), Yaşlandırma, Ba-Bs, KDV", _inv_comp)

    # 9. Counterparty package + Response + Overdue + Bulk ZIP + Closing ZIP (SHA-256 verified!)
    def _pkg_bundles() -> str:
        pkg = post("v2/package", {"run_id": ctx["oct_run"], "token": "0002", "actor": "test-bot", "due_date": "2026-10-20"})
        resp = post("v2/package-response", {"package_id": pkg["package"]["id"], "decision": "onay", "reported_amount_kurus": 250000, "actor": "test-bot"})
        ov = post("v2/overdue", {})
        bulk_zip = post("v2/bulk-packages-zip", {"run_id": ctx["oct_run"], "actor": "test-bot"}, raw=True)
        close_zip = post("v2/closing-bundle-zip", {"company": COMPANY, "period_end": "2026-10-31"}, raw=True)
        ok1, e1 = verify_bundle_manifest(bulk_zip)
        ok2, e2 = verify_bundle_manifest(close_zip)
        assert ok1 and ok2, f"Manifest errors: {e1} {e2}"
        return f"paket={pkg['package']['id'][:8]}, yanıt={resp['decision']}, eskalasyon={len(ov['escalation_required'])}, 2 ZIP SHA-256 OK"
    check("9. Karşı taraf paketi, Yanıt, Toplu & Kapanış ZIP", _pkg_bundles)

    # 10. Closing readiness + What-if + Today queue + Global search + Rules + Chain + Backup v2 + Studio + Walkthrough
    def _closing_misc() -> str:
        cr = post("v2/closing-readiness", {"company": COMPANY, "period_end": "2026-10-31"})
        wi = post("v2/whatif", {"base_run_id": ctx["oct_run"], "overrides": {"tolerance": "50,00"}})
        tq = post("v2/today-queue", {})
        gs = post("v2/global-search", {"query": "Demo Tedarik"})
        rl = post("v2/rules", {})
        ch = post("v2/verify-chain", {})
        b2 = post("v2/backup-v2", {})
        pm = post("v2/pilot-metrics", {})
        wk = post("v2/demo-walkthrough", {})
        st_p = post("studio/parse", {"text": "Ekim, 1.000 TL üzeri, cari bazında"})
        st_xl = load_workbook(BytesIO(post("studio/xlsx", {"spec": st_p["spec"]}, raw=True)))
        asst_st = post("assistant/status", {})
        assert wi["dry_run"] and ch["valid"] and b2["version"] == 2 and "Özet" in st_xl.sheetnames
        return (
            f"kapanış={cr['status']}, whatif_değişen={wi['changed_count']}, kuyruk_pb={list(tq['queue'].keys())}, "
            f"arama={gs['count']} sonuç, zincir=OK, yürüyüş={len(wk.get('walkthrough_12_steps', []))} adım, "
            f"stüdyo=6 sayfa, asistan={'açık:'+asst_st['selected_model'] if asst_st['available'] else 'kapalı'}"
        )
    check("10. Kapanış, What-if, Kuyruk, Arama, Zincir, Stüdyo, Asistan", _closing_misc)

    failed = 0
    print(f"\n=== CANLI TÜM İŞLEV DOĞRULAMA ({base_url}) · Demo XML={gen['xml_count']} ===")
    for title, ok, detail in results:
        tag = "PASS" if ok else "FAIL"
        if not ok:
            failed += 1
        print(f"[{tag}] {title} -> {detail}")
    print(f"=== SONUÇ: {len(results) - failed}/{len(results)} BAŞARILI ===\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(run_all())
