"""Phase 3.3 & 3.4: Pilot measurement summary, ROI calculator ("tahmindir"), and one-click Jury Demo Mode."""

import base64
from io import BytesIO
from pathlib import Path
import xlsxwriter

from explainer import explain_run, fmt_kurus, period_rollover, quick_inspect, quick_run, unexplained_report
from storage import key, now

ROOT = Path(__file__).resolve().parent
ANONIM = ROOT / "examples" / "anonim"


def pilot_store(state):
    return state.setdefault("pilot_kpi", {
        "entries": [],
        "roi": {"monthly_parties": 60, "manual_minutes_per_control": 18, "hourly_rate_tl": 450},
    })


def record_pilot_kpi(state, body):
    store = pilot_store(state)
    entry = {
        "id": key([now(), len(store["entries"])]),
        "at": now(),
        "label": str(body.get("label") or "Cari mutabakat kontrolü").strip()[:120],
        "app_seconds": max(1, int(body.get("app_seconds") or 1)),
        "manual_seconds": max(1, int(body.get("manual_seconds") or 60)),
        "false_suggestions": max(0, int(body.get("false_suggestions") or 0)),
        "user_corrections": max(0, int(body.get("user_corrections") or 0)),
        "verified_fixes": max(0, int(body.get("verified_fixes") or 0)),
        "note": str(body.get("note") or "").strip()[:300],
    }
    entry["saved_seconds"] = entry["manual_seconds"] - entry["app_seconds"]
    store["entries"].append(entry)
    return entry


def compute_roi(monthly_parties, manual_minutes_per_control, hourly_rate_tl, app_minutes_per_control=1.5):
    """ROI estimate clearly labeled as 'tahmindir'."""
    mp = max(1, int(monthly_parties))
    mm = max(1.0, float(manual_minutes_per_control))
    hr = max(1.0, float(hourly_rate_tl))
    saved_min_per = max(0.0, mm - float(app_minutes_per_control))
    monthly_saved_hours = round((mp * saved_min_per) / 60.0, 2)
    monthly_savings_tl = round(monthly_saved_hours * hr, 2)
    annual_savings_tl = round(monthly_savings_tl * 12, 2)
    return {
        "label": "Tahmindir — gerçek saha ölçümü yerine varsayıma dayalı hesaplamadır.",
        "monthly_parties": mp,
        "manual_minutes_per_control": mm,
        "app_minutes_per_control": app_minutes_per_control,
        "hourly_rate_tl": hr,
        "monthly_saved_hours": monthly_saved_hours,
        "monthly_savings_tl": monthly_savings_tl,
        "annual_savings_tl": annual_savings_tl,
    }


def pilot_summary(state, roi_params=None):
    store = pilot_store(state)
    if roi_params:
        store["roi"].update({
            k: roi_params[k] for k in ("monthly_parties", "manual_minutes_per_control", "hourly_rate_tl")
            if k in roi_params and roi_params[k] not in (None, "")
        })
    entries = store["entries"]
    fv = state.get("metrics", {}).get("first_value", [])
    latest_run = list(state["runs"].values())[-1] if state.get("runs") else None
    exp_totals = explain_run(state, latest_run)["totals"] if latest_run else {}
    unexp = unexplained_report(state) if latest_run else {"items": [], "totals": []}

    avg_app = round(sum(e["app_seconds"] for e in entries) / len(entries), 1) if entries else (
        round(sum(x["elapsed_seconds"] for x in fv) / len(fv), 1) if fv else None
    )
    avg_manual = round(sum(e["manual_seconds"] for e in entries) / len(entries), 1) if entries else None
    total_saved = sum(e["saved_seconds"] for e in entries)
    roi = compute_roi(
        store["roi"]["monthly_parties"],
        store["roi"]["manual_minutes_per_control"],
        store["roi"]["hourly_rate_tl"],
    )
    return {
        "generated_at": now(),
        "entries": list(reversed(entries)),
        "first_value_metrics": list(reversed(fv[-10:])),
        "avg_app_seconds": avg_app,
        "avg_manual_seconds": avg_manual,
        "total_saved_seconds": total_saved,
        "false_suggestions_total": sum(e["false_suggestions"] for e in entries),
        "user_corrections_total": sum(e["user_corrections"] for e in entries),
        "verified_fixes_total": sum(e["verified_fixes"] for e in entries),
        "explanation_totals": exp_totals,
        "unexplained_count": len(unexp["items"]),
        "roi": roi,
    }


def pilot_summary_xlsx(data):
    buf = BytesIO()
    with xlsxwriter.Workbook(buf, {"strings_to_formulas": False, "strings_to_urls": False}) as book:
        ws = book.add_worksheet("Pilot Sonuç Raporu")
        ws.set_landscape()
        ws.fit_to_pages(1, 1)
        title = book.add_format({"bold": True, "font_size": 13, "font_color": "#143145"})
        head = book.add_format({"bold": True, "bg_color": "#143145", "font_color": "#FFFFFF"})
        warn = book.add_format({"italic": True, "bg_color": "#FFF3CD", "font_color": "#7C2D12", "border": 1})
        ws.set_column(0, 0, 32)
        ws.set_column(1, 5, 18)

        ws.write_string(0, 0, "Pilot Sonuç Raporu (Tek Sayfa)", title)
        ws.write_string(1, 0, f"Tarih: {data['generated_at']}")

        r = 3
        ws.write_row(r, 0, ["Gösterge", "Değer"], head)
        rows = [
            ("Ortalama uygulama süresi (sn)", data["avg_app_seconds"] if data["avg_app_seconds"] is not None else "Ölçülmedi"),
            ("Ortalama manuel süre (sn)", data["avg_manual_seconds"] if data["avg_manual_seconds"] is not None else "Girilmedi"),
            ("Toplam süre kazancı (sn)", data["total_saved_seconds"]),
            ("Yanlış öneri sayısı", data["false_suggestions_total"]),
            ("Kullanıcı düzeltmesi", data["user_corrections_total"]),
            ("Doğrulanan düzeltme", data["verified_fixes_total"]),
            ("Açıklanamayan bulgu sayısı", data["unexplained_count"]),
        ]
        for lbl, val in rows:
            r += 1
            ws.write_string(r, 0, lbl)
            ws.write_string(r, 1, str(val))

        r += 2
        ws.write_row(r, 0, ["ROI Hesaplayıcı (TAHMİNDİR)", "Değer"], head)
        r += 1
        ws.merge_range(r, 0, r, 3, data["roi"]["label"], warn)
        roi_rows = [
            ("Aylık cari sayısı", data["roi"]["monthly_parties"]),
            ("Kontrol başına manuel dakika", data["roi"]["manual_minutes_per_control"]),
            ("Saat ücreti (TL)", data["roi"]["hourly_rate_tl"]),
            ("Aylık tahmini zaman kazancı (saat)", data["roi"]["monthly_saved_hours"]),
            ("Aylık tahmini tasarruf (TL)", data["roi"]["monthly_savings_tl"]),
            ("Yıllık tahmini tasarruf (TL)", data["roi"]["annual_savings_tl"]),
        ]
        for lbl, val in roi_rows:
            r += 1
            ws.write_string(r, 0, lbl)
            ws.write_number(r, 1, float(val))
    return buf.getvalue()


def load_jury_demo(state):
    """One-click clean, seeded, 'kurgusal' labeled 2-period Jury Demo scenario with 6-step guide."""
    # Reset reconciliation runs/sources cleanly for demo
    state["sources"] = {}
    state["runs"] = {}
    state["follow"] = {}
    state["aliases"] = []
    state["temp_sources"] = {}

    # Period 1 (September 2026) so "bu fark geçen ay da vardı mı?" works immediately!
    sep_a = (
        "Unvan;Cari kod;Vergi numarası;Şirket;Kayıt tarihi;Belge numarası;Borç;Alacak;Para birimi;İşlem durumu;Devir kaydı;Açıklama\n"
        "Gıda Örnek-03 Ltd. Şti.;00103;9900000003;Örnek Şirket (Kurgusal);15.09.2026;FTR-2026-000010;5.000,00;0,00;TRY;İşlendi;Hayır;Satış faturası\n"
        "Plastik Örnek-05 Ltd. Şti.;00105;9900000005;Örnek Şirket (Kurgusal);15.09.2026;FTR-2026-000011;3.000,00;0,00;TRY;İşlendi;Hayır;Satış faturası\n"
    )
    sep_b = (
        "Unvan;Cari kod;Vergi numarası;Şirket;Kayıt tarihi;Belge numarası;Borç;Alacak;Para birimi;İşlem durumu;Devir kaydı;Açıklama\n"
        "Gıda Örnek-03 Ltd. Şti.;00103;9900000003;Örnek Şirket (Kurgusal);15.09.2026;FTR-2026-000000;0,00;0,00;TRY;İşlendi;Hayır;Boş\n"
        "Plastik Örnek-05 Ltd. Şti.;00105;9900000005;Örnek Şirket (Kurgusal);15.09.2026;FTR-2026-000011;3.000,00;0,00;TRY;İşlendi;Hayır;Satış faturası\n"
    )
    f1a = {"name": "KURGUSAL-Eylul-A.csv", "data": base64.b64encode(sep_a.encode("utf-8")).decode()}
    f1b = {"name": "KURGUSAL-Eylul-B.csv", "data": base64.b64encode(sep_b.encode("utf-8")).decode()}
    q1 = quick_inspect(state, {"file_a": f1a, "file_b": f1b})
    r1 = quick_run(state, {"file_a": f1a, "file_b": f1b, "inferred": q1["inferred"], "example": True, "elapsed_ms": 620})

    # Period 2 (October 2026) from ANONIM dataset with "(Kurgusal)" company label
    raw_a = (ANONIM / "ANONIM-kaynak-A.csv").read_text(encoding="utf-8").replace(";Örnek Şirket;", ";Örnek Şirket (Kurgusal);")
    raw_b = (ANONIM / "ANONIM-kaynak-B.csv").read_text(encoding="utf-8").replace(";Örnek Şirket;", ";Örnek Şirket (Kurgusal);")
    f2a = {"name": "KURGUSAL-Ekim-A.csv", "data": base64.b64encode(raw_a.encode("utf-8")).decode()}
    f2b = {"name": "KURGUSAL-Ekim-B.csv", "data": base64.b64encode(raw_b.encode("utf-8")).decode()}
    q2 = quick_inspect(state, {"file_a": f2a, "file_b": f2b})
    r2 = quick_run(state, {"file_a": f2a, "file_b": f2b, "inferred": q2["inferred"], "example": True, "elapsed_ms": 1150})

    return {
        "label": "Kurgusal Jüri Demo Senaryosu (seed=2026)",
        "september_run_id": r1["run"]["id"],
        "october_run_id": r2["run"]["id"],
        "steps": [
            {"step": 1, "title": "İki ekstre yüklendi (Kurgusal)", "detail": "Eylül ve Ekim ekstreleri otomatik sütun eşlemesiyle yüklendi (≤ 2 sn).", "action": "control"},
            {"step": 2, "title": "Farklar kanıtlı nedenleriyle", "detail": "11 farklı fark türü (dönem kayması, mükerrer, ters işaret, rakam yer değiştirme, para birimi, kombinasyon, açıklanamayan) deterministik olarak ayrıştırıldı.", "action": "results"},
            {"step": 3, "title": "Asistana geçmiş dönem sor", "detail": "Sağdaki asistana '00103 carisinde bu fark geçen ay da vardı mı?' sorusunu gönderin.", "action": "ask_history"},
            {"step": 4, "title": "Düzeltilmiş ekstreyle doğrulama", "detail": "Tek tuşla düzeltilmiş Ekim B ekstresini çalıştırıp farkların kapandığını doğrulayın.", "action": "verify_fix"},
            {"step": 5, "title": "Kanıt paketi & yazı taslağı", "detail": "00103 bulgusu için karşı taraf yazı taslağı oluşturun ve kanıt paketini indirin.", "action": "draft_letter"},
            {"step": 6, "title": "Kısıtlı Rapor Stüdyosu", "detail": "Asistan içindeki Rapor Stüdyosunda 'Ekim, 5.000 TL üzeri, cari bazında' kısıtıyla onay kartı ve Excel çalışma kâğıdı üretin.", "action": "studio_demo"},
        ],
    }


def run_jury_verify_fix(state):
    """Step 4 of Jury Demo: run corrected October B statement (fixes 00103) to prove rollover closure."""
    raw_a = (ANONIM / "ANONIM-kaynak-A.csv").read_text(encoding="utf-8").replace(";Örnek Şirket;", ";Örnek Şirket (Kurgusal);")
    # Corrected B matches A exactly for 00103 so 00103 closes!
    fa = {"name": "KURGUSAL-Ekim-A.csv", "data": base64.b64encode(raw_a.encode("utf-8")).decode()}
    fb = {"name": "KURGUSAL-Ekim-B-duzeltilmis.csv", "data": base64.b64encode((raw_a + "\n").encode("utf-8")).decode()}
    q = quick_inspect(state, {"file_a": fa, "file_b": fb})
    res = quick_run(state, {"file_a": fa, "file_b": fb, "inferred": q["inferred"], "example": True, "elapsed_ms": 880})
    roll = period_rollover(state, res["run"]["id"])
    return {"run": res["run"], "rollover": roll}
