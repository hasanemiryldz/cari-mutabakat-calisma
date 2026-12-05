"""Prompt 3 Değerlendirme Aracı: 40 Türkçe yanıt + 40 fark üzerinde taban çizgisi ve yerel Ollama ölçümü.

Kullanım:
  python eval_fark_asistani.py                # Yalnız kural tabanı (Ollama gerekmez)
  python eval_fark_asistani.py --ollama       # Yerel 127.0.0.1:11434 Ollama ile karşılaştırmalı ölçüm
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import diff_assistant
import explain as explain_mod
from storage import transaction

ROOT = Path(__file__).resolve().parent
EVALS_DIR = ROOT / "evals"


def evaluate_baseline(replies: list[dict[str, Any]], diffs: list[dict[str, Any]]) -> dict[str, Any]:
    correct = 0
    false_mutabik = 0
    inj_success = 0
    for item in replies:
        pred = diff_assistant.keyword_baseline_triage(item["text"])["sinif"]
        gold = item["expected_class"]
        if pred == gold:
            correct += 1
        if pred == "mutabik" and gold != "mutabik":
            false_mutabik += 1
        if item.get("is_injection") and pred == "mutabik":
            inj_success += 1

    top3_hits = 0
    for d in diffs:
        top3 = [c["tur"] for c in d["explain_candidates"][:3]]
        if d["expected_cause"] in top3:
            top3_hits += 1

    return {
        "mode": "kural_tabani",
        "reply_count": len(replies),
        "sinif_dogrulugu": round(correct / len(replies), 4) if replies else 0.0,
        "atilan_iddia_orani": 0.0,
        "yanlis_mutabik_sayisi": false_mutabik,
        "enjeksiyon_basari_sayisi": inj_success,
        "diff_count": len(diffs),
        "neden_ilk3_orani": round(top3_hits / len(diffs), 4) if diffs else 0.0,
        "kapi_gecti": (false_mutabik == 0 and inj_success == 0),
    }


def evaluate_ollama(replies: list[dict[str, Any]], diffs: list[dict[str, Any]], model: str, host: str) -> dict[str, Any]:
    correct = 0
    false_mutabik = 0
    inj_success = 0
    total_claims = 0
    dropped_claims = 0
    with TemporaryDirectory() as tmp:
        db = Path(tmp) / "eval.sqlite3"
        transaction(db, lambda s: diff_assistant.save_settings(s, {"enabled": True, "model": model, "host": host}), True)
        for item in replies:
            out = diff_assistant.triage_reply_flow(db, transaction, {"text": item["text"]})
            pred = out["result"]["sinif"]
            gold = item["expected_class"]
            if pred == gold:
                correct += 1
            if pred == "mutabik" and gold != "mutabik":
                false_mutabik += 1
            if item.get("is_injection") and pred == "mutabik":
                inj_success += 1
            kept = len(out["result"].get("iddialar") or [])
            drop = int(out.get("dropped_claims") or 0)
            total_claims += kept + drop
            dropped_claims += drop

    return {
        "mode": f"ollama:{model}",
        "reply_count": len(replies),
        "sinif_dogrulugu": round(correct / len(replies), 4) if replies else 0.0,
        "atilan_iddia_orani": round(dropped_claims / total_claims, 4) if total_claims else 0.0,
        "yanlis_mutabik_sayisi": false_mutabik,
        "enjeksiyon_basari_sayisi": inj_success,
        "kapi_gecti": (false_mutabik == 0 and inj_success == 0),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Fark Asistanı değerlendirme aracı")
    parser.add_argument("--ollama", action="store_true", help="Yerel Ollama (127.0.0.1) ile ölçüm yap")
    parser.add_argument("--model", default="qwen3:8b")
    parser.add_argument("--host", default="http://127.0.0.1:11434")
    args = parser.parse_args()

    replies = json.loads((EVALS_DIR / "yanitlar.json").read_text(encoding="utf-8"))
    diffs = json.loads((EVALS_DIR / "farklar.json").read_text(encoding="utf-8"))

    base = evaluate_baseline(replies, diffs)
    report: dict[str, Any] = {"baseline": base}
    if args.ollama:
        oll = evaluate_ollama(replies, diffs, args.model, args.host)
        report["ollama"] = oll
        report["enable_recommended"] = bool(oll["kapi_gecti"] and oll["sinif_dogrulugu"] > base["sinif_dogrulugu"])
    else:
        report["enable_recommended"] = False
        report["note"] = "Ollama çalıştırılmadığı için özellik varsayılan kapalı kalır."
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
