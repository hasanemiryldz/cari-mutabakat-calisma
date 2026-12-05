"""Phase 3.1: Evaluate deterministic explain_difference classifier on seeded synthetic benchmark.

Produces Markdown and Excel tables with per-type precision, recall, false suggestion rate, and unexplained rate.
"""

import argparse
import base64
from collections import Counter, defaultdict
from io import BytesIO
from pathlib import Path
import tempfile
import xlsxwriter

from benchmark_gen import generate_benchmark_dataset, write_csv_rows
from explainer import explain_run, quick_inspect, quick_run

SYNTHETIC_BANNER = "Sentetik veridir, piyasa doğrulaması değildir."


def run_benchmark(seed=202601):
    a_rows, b_rows, truth = generate_benchmark_dataset(seed)
    with tempfile.TemporaryDirectory() as tmp:
        pa, pb = Path(tmp) / "A.csv", Path(tmp) / "B.csv"
        write_csv_rows(pa, a_rows)
        write_csv_rows(pb, b_rows)
        fa = {"name": "BENCH-kaynak-A.csv", "data": base64.b64encode(pa.read_bytes()).decode()}
        fb = {"name": "BENCH-kaynak-B.csv", "data": base64.b64encode(pb.read_bytes()).decode()}

    state = {"sources": {}, "runs": {}, "templates": {}, "follow": {}, "aliases": [], "evidence": {}}
    q = quick_inspect(state, {"file_a": fa, "file_b": fb})
    res = quick_run(state, {"file_a": fa, "file_b": fb, "inferred": q["inferred"], "example": True})
    run = state["runs"][res["run"]["id"]]
    exps = explain_run(state, run)["by_id"]

    # Collapse per-account predictions (if a party has TRY+EUR rows, take non-empty primary_type)
    preds = {}
    for row in run["results"]:
        acc = row["token"]
        ptype = exps[row["id"]].get("primary_type") or ""
        if ptype and (acc not in preds or preds[acc] == ""):
            preds[acc] = ptype
        elif acc not in preds:
            preds[acc] = ""

    all_types = sorted(set(truth.values()) | {v for v in preds.values() if v})
    tp, fp, fn = Counter(), Counter(), Counter()
    false_suggestions = 0
    clean_accounts = 0

    for acc in sorted(set(preds) | set(truth)):
        gt = truth.get(acc, "")
        pr = preds.get(acc, "")
        if gt == "":
            clean_accounts += 1
            if pr != "":
                false_suggestions += 1
                fp[pr] += 1
        else:
            if pr == gt:
                tp[gt] += 1
            else:
                fn[gt] += 1
                if pr:
                    fp[pr] += 1

    per_type = []
    for t in all_types:
        p = tp[t] / (tp[t] + fp[t]) if (tp[t] + fp[t]) else 0.0
        r = tp[t] / (tp[t] + fn[t]) if (tp[t] + fn[t]) else 0.0
        per_type.append({
            "type": t, "tp": tp[t], "fp": fp[t], "fn": fn[t],
            "precision": round(p, 4), "recall": round(r, 4),
        })

    total_injected = len(truth)
    total_tp = sum(tp.values())
    unexplained_preds = sum(1 for acc, pr in preds.items() if pr == "aciklanamiyor")
    diff_preds = sum(1 for acc, pr in preds.items() if pr != "")

    return {
        "banner": SYNTHETIC_BANNER,
        "seed": seed,
        "rows_a": len(a_rows),
        "rows_b": len(b_rows),
        "total_parties": len(preds),
        "injected_parties": total_injected,
        "clean_parties": clean_accounts,
        "overall_accuracy": round(total_tp / max(1, total_injected), 4),
        "false_suggestion_rate": round(false_suggestions / max(1, clean_accounts), 4),
        "unexplained_rate": round(unexplained_preds / max(1, diff_preds), 4),
        "per_type": per_type,
    }


def benchmark_markdown(result):
    lines = [
        f"> **{result['banner']}**",
        "",
        f"- Tohum (seed): `{result['seed']}`",
        f"- Satır sayısı: A = `{result['rows_a']}`, B = `{result['rows_b']}`",
        f"- Toplam cari: `{result['total_parties']}` (enjekte edilen: `{result['injected_parties']}`, temiz: `{result['clean_parties']}`)",
        f"- Genel doğruluk (enjekte edilenlerde): `{result['overall_accuracy'] * 100:.1f}%`",
        f"- Yanlış öneri oranı (temiz carilerde): `{result['false_suggestion_rate'] * 100:.1f}%`",
        f"- Açıklanamayan oranı: `{result['unexplained_rate'] * 100:.1f}%`",
        "",
        "| Fark Türü | TP | FP | FN | Precision | Recall |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for row in result["per_type"]:
        lines.append(
            f"| `{row['type']}` | {row['tp']} | {row['fp']} | {row['fn']} | {row['precision']*100:.1f}% | {row['recall']*100:.1f}% |"
        )
    return "\n".join(lines) + "\n"


def benchmark_xlsx(result):
    buf = BytesIO()
    with xlsxwriter.Workbook(buf, {"strings_to_formulas": False, "strings_to_urls": False}) as book:
        ws = book.add_worksheet("Benchmark Sonuçları")
        warn = book.add_format({"bold": True, "bg_color": "#FFF3CD", "font_color": "#7C2D12", "border": 1})
        head = book.add_format({"bold": True, "bg_color": "#143145", "font_color": "#FFFFFF"})
        pct = book.add_format({"num_format": "0.0%"})
        ws.merge_range(0, 0, 0, 5, result["banner"], warn)
        ws.write_row(2, 0, ["Tohum", result["seed"], "A Satır", result["rows_a"], "B Satır", result["rows_b"]])
        ws.write_row(3, 0, ["Genel Doğruluk", result["overall_accuracy"], "Yanlış Öneri Oranı", result["false_suggestion_rate"], "Açıklanamayan Oranı", result["unexplained_rate"]])
        ws.write_number(3, 1, result["overall_accuracy"], pct)
        ws.write_number(3, 3, result["false_suggestion_rate"], pct)
        ws.write_number(3, 5, result["unexplained_rate"], pct)
        ws.write_row(5, 0, ["Fark Türü", "TP", "FP", "FN", "Precision", "Recall"], head)
        ws.set_column(0, 0, 24)
        ws.set_column(1, 5, 14)
        for i, row in enumerate(result["per_type"], 6):
            ws.write_string(i, 0, row["type"])
            ws.write_number(i, 1, row["tp"])
            ws.write_number(i, 2, row["fp"])
            ws.write_number(i, 3, row["fn"])
            ws.write_number(i, 4, row["precision"], pct)
            ws.write_number(i, 5, row["recall"], pct)
    return buf.getvalue()


def main():
    parser = argparse.ArgumentParser(description="Deterministik sınıflandırıcı benchmark koşucusu")
    parser.add_argument("--seed", type=int, default=202601)
    parser.add_argument("--md", type=Path, default=Path("BENCHMARK_RAPORU.md"))
    parser.add_argument("--xlsx", type=Path, default=Path("ornek-raporlar/BENCHMARK-Sonuclari.xlsx"))
    args = parser.parse_args()
    res = run_benchmark(args.seed)
    md = benchmark_markdown(res)
    args.md.write_text(md, encoding="utf-8")
    args.xlsx.parent.mkdir(parents=True, exist_ok=True)
    args.xlsx.write_bytes(benchmark_xlsx(res))
    print(md)


if __name__ == "__main__":
    main()
