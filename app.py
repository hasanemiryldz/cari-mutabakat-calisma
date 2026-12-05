import argparse
import base64
import binascii
import csv
import json
import secrets
import webbrowser
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, urlsplit
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from openpyxl.utils.exceptions import InvalidFileException

import bundles
import closing as closing_mod
from control import RESULTS, STATUSES, compare
from core import store as norm_store
from core import workspace_core
import diff_assistant
import erp_templates
import explain as explain_mod
from explainer import (
    UNEXPLAINED_ADVISORY,
    explain_difference,
    explain_run,
    period_rollover,
    quick_inspect,
    quick_run,
    unexplained_report,
    unexplained_xlsx,
)
import followup
import intake
import mailer
import package as cp_package
import patterns
import pilot_metrics as pmetrics
from report import report, xlsx
import resolver
from sources import FIELDS, GROUPS, MEASURES, TYPES, inspect, metadata
from storage import backup_database, transaction
from tracking import (
    CLOSING_CATEGORIES,
    DEFAULT,
    REPORT_FIELDS,
    apply_template,
    detail,
    follow,
    preview_alias_impact,
    run_of,
    save_alias,
    save_template,
    source_keys,
    suggest_aliases,
    summary,
)
import whatif

ROOT = Path(__file__).resolve().parent
ASSETS = {
    "/": ("index.html", "text/html"),
    "/style.css": ("style.css", "text/css"),
    "/boot.js": ("boot.js", "text/javascript"),
    "/ui.js": ("ui.js", "text/javascript"),
    "/mvp.js": ("mvp.js", "text/javascript"),
    "/mail.js": ("mail.js", "text/javascript"),
    "/v2_ui.js": ("v2_ui.js", "text/javascript"),
}


def _reports_overview():
    def _read_txt(name):
        p = ROOT / name
        return p.read_text(encoding="utf-8") if p.exists() else ""

    tests = sorted(p.name for p in ROOT.glob("test_*.py"))
    return {
        "test_files": tests,
        "teslim_raporu": _read_txt("TESLIM-RAPORU.md"),
        "benchmark_raporu": _read_txt("BENCHMARK_RAPORU.md"),
    }


def _run_live_tests():
    import subprocess
    import sys
    import time

    t0 = time.monotonic()
    proc = subprocess.run(
        [sys.executable, "-m", "unittest", "test_acceptance_s01_s16.py", "test_mail.py", "test_prompt2.py"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=90,
    )
    elapsed = round(time.monotonic() - t0, 2)
    out = (proc.stderr or proc.stdout or "").strip()
    last_lines = "\n".join(out.splitlines()[-10:])
    return {"ok": proc.returncode == 0, "elapsed_s": elapsed, "summary": last_lines}


def _verify_chain_db(db):
    with closing(norm_store.connect(db)) as conn:
        ok, head = norm_store.verify_event_chain(conn)
    return {"valid": ok, "head_hash": head}


def state_view(s):
    return {
        "sources": [metadata(x) for x in s["sources"].values()],
        "runs": [summary(r) for r in reversed(list(s["runs"].values()))],
        "templates": list(s["templates"].values()),
        "aliases": [a for a in s["aliases"] if a["active"]],
        "packages": list((s.get("packages") or {}).values()),
        "follow_count": len(s.get("follow") or {}),
        "audit_log": (s.get("audit_log") or [])[-50:],
        "experimental_modules": bool(s.get("experimental_modules", False)),
        "mode": workspace_core.workspace_mode(s),
        "first_value_metrics": s.get("metrics", {}).get("first_value", [])[-10:],
    }


def get_run(s, body):
    run = run_of(s, body["id"])
    tracking = s["follow"]
    exps = explain_run(s, run)
    return {
        **summary(run),
        "results": [
            {
                **r,
                "status": tracking.get(r["id"], {}).get("status", ""),
                "due_date": tracking.get(r["id"], {}).get("due_date", ""),
                "category": tracking.get(r["id"], {}).get("category", ""),
                "verification": tracking.get(r["id"], {}).get("verification", ""),
                "explanation": exps["by_id"].get(r["id"], {}),
            }
            for r in run["results"]
        ],
        "explanation_totals": exps["totals"],
        "issues": [
            {"role": role.upper(), "number": r["number"], "error": r["error"]}
            for role in ("a", "b")
            for r in run["issues_" + role]
        ],
    }


def get_detail(s, body):
    d = detail(s, body)
    run = run_of(s, body["run"])
    d["explanation"] = explain_difference(s, run, d["row"])
    return d


def create_server(port, db):
    token = secrets.token_urlsafe(24)

    class Handler(BaseHTTPRequestHandler):
        def reply(self, data, status=200, ctype="application/json", filename=None):
            if not isinstance(data, bytes):
                data = json.dumps(data, ensure_ascii=False, default=str).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
            )
            if filename:
                self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(filename, safe='')}")
            self.end_headers()
            self.wfile.write(data)

        def allowed(self):
            if self.headers.get("Host") in {
                f"127.0.0.1:{self.server.server_port}",
                f"localhost:{self.server.server_port}",
            }:
                return True
            self.reply({"error": "Yerel uygulama adresini kullanın."}, 403)
            return False

        def do_GET(self):
            if not self.allowed():
                return
            path = urlsplit(self.path).path
            if path in ASSETS:
                filename, ctype = ASSETS[path]
                self.reply((ROOT / "web" / filename).read_bytes(), ctype=ctype + "; charset=utf-8")
            elif path == "/api/config":
                self.reply({
                    "token": token,
                    "fields": FIELDS,
                    "types": TYPES,
                    "measures": MEASURES,
                    "groups": GROUPS,
                    "results": RESULTS,
                    "statuses": STATUSES,
                    "closing_categories": CLOSING_CATEGORIES,
                    "report_fields": REPORT_FIELDS,
                    "defaults": DEFAULT,
                    "erp_profiles": erp_templates.list_erp_profiles(),
                    "unexplained_advisory": UNEXPLAINED_ADVISORY,
                })
            elif path == "/api/state":
                self.reply(transaction(db, state_view))
            else:
                self.reply({"error": "Sayfa bulunamadı."}, 404)

        def do_POST(self):
            if not self.allowed():
                return
            if self.headers.get("X-Kontrol-Token") != token:
                self.reply({"error": "Sayfayı yenileyip tekrar deneyin."}, 403)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                limit = 256 if self.path == "/api/restore" else 15
                if not 0 < length <= limit * 1024 * 1024:
                    raise ValueError("İstek boyutu geçersiz.")
                body = json.loads(self.rfile.read(length))

                if self.path in ("/api/preview", "/api/validate", "/api/import"):
                    action = self.path.rsplit("/", 1)[1]
                    self.reply(transaction(db, lambda s: inspect(s, body, action), action == "import"))
                    return
                if self.path == "/api/mail-prepare":
                    result = transaction(db, lambda s: mailer.prepare(s, body), True)
                    if body.get("send") and result["auto"]:
                        result["delivery"] = mailer.send_flow(db, transaction, {"ids": result["draft_ids"], "actor": body.get("actor", "kullanici"), "role": body.get("role", "")})
                    self.reply(result)
                    return
                if self.path == "/api/mail-send":
                    self.reply(mailer.send_flow(db, transaction, body))
                    return
                if self.path == "/api/mail-test":
                    self.reply(mailer.test_flow(db, transaction))
                    return
                if self.path == "/api/mail-imap-poll":
                    self.reply(mailer.poll_imap(db, transaction))
                    return
                if self.path == "/api/mail-migrate-db":
                    self.reply(transaction(db, lambda s: mailer.migrate_mail_to_sqlite_tables(db, s)))
                    return
                if self.path == "/api/ai-triage":
                    self.reply(diff_assistant.triage_reply_flow(db, transaction, body))
                    return
                if self.path == "/api/ai-rank-reasons":
                    self.reply(diff_assistant.rank_reasons_flow(db, transaction, body))
                    return
                if self.path == "/api/xlsx":
                    self.reply(
                        xlsx(transaction(db, lambda s: report(s, body))),
                        ctype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        filename="cari-mutabakat-fark-listesi.xlsx",
                    )
                    return
                if self.path == "/api/unexplained-xlsx":
                    self.reply(
                        unexplained_xlsx(transaction(db, lambda s: unexplained_report(s, body))),
                        ctype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        filename="aciklanamayan-farklar.xlsx",
                    )
                    return
                if self.path == "/api/v2/what-changed-xlsx":
                    diff = transaction(db, lambda s: patterns.what_changed(s, body["old_run_id"], body["new_run_id"]))
                    self.reply(
                        patterns.export_what_changed_xlsx(diff),
                        ctype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        filename="ne-degisti.xlsx",
                    )
                    return
                if self.path == "/api/v2/package-xlsx":
                    pkg = transaction(
                        db,
                        lambda s: cp_package.build_counterparty_package(
                            s,
                            body["run_id"],
                            body["token"],
                            body.get("actor", "kullanici"),
                            recipient_email=body.get("email", ""),
                            due_date=body.get("due_date", ""),
                        ),
                        True,
                    )
                    self.reply(
                        pkg["xlsx"],
                        ctype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        filename="mutabakat-paylasim-paketi.xlsx",
                    )
                    return
                if self.path == "/api/v2/bulk-packages-zip":
                    zbytes = transaction(
                        db, lambda s: bundles.build_bulk_packages_zip(s, body["run_id"], body.get("actor", "kullanici")), True
                    )
                    self.reply(zbytes, ctype="application/zip", filename="toplu-karsi-taraf-paketleri.zip")
                    return
                if self.path == "/api/v2/closing-bundle-zip":
                    head = _verify_chain_db(db)["head_hash"]
                    zbytes = transaction(
                        db, lambda s: bundles.build_closing_bundle_zip(s, body["company"], body["period_end"], chain_head=head)
                    )
                    self.reply(zbytes, ctype="application/zip", filename="mutabakat-kanit-paketi.zip")
                    return
                if self.path == "/api/backup":
                    self.reply(transaction(db, workspace_core.backup), filename="mutabakat-calisma-alani-yedek.json")
                    return
                if self.path == "/api/original-file":
                    item = transaction(db, lambda s: s["sources"].get(body.get("id")))
                    if not item or not item.get("content"):
                        raise ValueError("Özgün dosya bulunamadı.")
                    self.reply(base64.b64decode(item["content"]), ctype="application/octet-stream", filename=item["name"])
                    return
                if self.path == "/api/evidence":
                    item = transaction(db, lambda s: s["evidence"].get(body.get("id")))
                    if not item:
                        raise ValueError("Kanıt dosyası bulunamadı.")
                    self.reply(base64.b64decode(item["data"]), ctype="application/octet-stream", filename=item["name"])
                    return

                def remove_alias(s, b):
                    entry = next((a for a in s["aliases"] if a["id"] == b.get("id")), None)
                    if not entry:
                        raise ValueError("Eşleştirme bulunamadı.")
                    entry["active"] = False
                    workspace_core.log_audit_event(
                        s, b.get("actor", "kullanici"), "alias", entry["id"], "devre_dışı",
                        version=str(entry.get("version", "")), detail=f"{entry['b']} → {entry['a']}",
                    )
                    return True

                def get_source_row(s, b):
                    src = s["sources"].get(b.get("source_id"))
                    if not src:
                        raise ValueError("Kaynak bulunamadı.")
                    num = int(b.get("row_number", 0))
                    row = next((r for r in src["rows"] if r["number"] == num), None)
                    if not row:
                        raise ValueError("Satır bulunamadı.")
                    return {"source": src["name"], "sheet": src["sheet"], "header": src["header"], "row": row}

                def toggle_experimental(s, b):
                    s["experimental_modules"] = bool(b.get("enabled", False))
                    return {"experimental_modules": s["experimental_modules"]}

                actions = {
                    "run": (compare, True),
                    "result": (get_run, False),
                    "detail": (get_detail, False),
                    "follow": (follow, True),
                    "quick-inspect": (quick_inspect, False),
                    "quick-run": (quick_run, True),
                    "rollover": (lambda s, b: period_rollover(s, b["id"]), False),
                    "unexplained-report": (unexplained_report, False),
                    "source-row": (get_source_row, False),
                    "alias": (save_alias, True),
                    "unalias": (remove_alias, True),
                    "alias-keys": (lambda s, b: source_keys(s, b.get("company", ""), b.get("group", "account")), False),
                    "alias-suggest": (lambda s, b: suggest_aliases(s, b.get("company", ""), b.get("group", "account"), b.get("a", ""), b.get("b", "")), False),
                    "alias-preview": (lambda s, b: preview_alias_impact(s, b.get("company", ""), b.get("group", "account"), b.get("a", ""), b.get("b", "")), False),
                    "save-template": (save_template, True),
                    "apply-template": (apply_template, False),
                    "report": (report, False),
                    "restore": (workspace_core.restore, True),
                    "delete-source": (workspace_core.delete_source, True),
                    "audit-verify": (lambda s, b: workspace_core.verify_audit_log(s), False),
                    "experimental-flag": (toggle_experimental, True),
                    "erp-detect": (lambda s, b: erp_templates.detect_erp_and_map(b.get("header") or [], b.get("erp_id", "")), False),
                    "mail-state": (lambda s, b: mailer.view(s), False),
                    "mail-settings": (mailer.save_settings, True),
                    "mail-template": (mailer.save_templates, True),
                    "mail-contact": (mailer.save_contact, True),
                    "mail-item": (mailer.item_action, True),
                    "mail-preview": (mailer.preview, False),
                    "mail-public-reply": (mailer.public_reply, True),
                    "mail-ingest-raw": (mailer.ingest_raw_replies, True),
                    "mail-reminders": (mailer.prepare_reminders, True),
                    "mail-weekly-metrics": (lambda s, b: mailer.weekly_pilot_metrics(s), False),
                    "mail-kvkk-erase": (mailer.kvkk_erase_contact, True),
                    "explain": (explain_mod.explain, False),
                    "ai-state": (lambda s, b: diff_assistant.store(s), False),
                    "ai-settings": (diff_assistant.save_settings, True),
                    "ai-apply-triage": (diff_assistant.apply_triage_suggestion, True),
                    "ai-feedback": (diff_assistant.record_feedback, True),
                    "jury-demo/load": (lambda s, b: pmetrics.load_jury_demo(s), True),
                    "jury-demo/verify-fix": (lambda s, b: pmetrics.run_jury_verify_fix(s), True),
                    "v2/resolve": (lambda s, b: {"cards": resolver.prioritize_cards(resolver.build_run_cards(s, run_of(s, b["run_id"])))}, False),
                    "v2/what-changed": (lambda s, b: patterns.what_changed(s, b["old_run_id"], b["new_run_id"]), False),
                    "v2/intake-preview": (lambda s, b: intake.preview_bulk_fix(b.get("rows") or [], b.get("mapping") or {}, profile=b.get("profile"), allow_2y=bool(b.get("allow_2y")), accept_formula_cache=bool(b.get("accept_formula_cache"))), False),
                    "v2/intake-apply": (lambda s, b: intake.apply_bulk_fix(s, b.get("source_id", ""), b.get("rows") or [], b.get("mapping") or {}, b.get("actor", "kullanici"), profile=b.get("profile"), allow_2y=bool(b.get("allow_2y")), accept_formula_cache=bool(b.get("accept_formula_cache"))), True),
                    "v2/package": (lambda s, b: {k: v for k, v in cp_package.build_counterparty_package(s, b["run_id"], b["token"], b.get("actor", "kullanici"), recipient_email=b.get("email", ""), due_date=b.get("due_date", "")).items() if k in ("package", "html")}, True),
                    "v2/package-mark-sent": (lambda s, b: cp_package.mark_package_sent(s, b["package_id"], b.get("actor", "kullanici")), True),
                    "v2/package-response": (lambda s, b: cp_package.import_counterparty_response(s, b["package_id"], b["decision"], int(b["reported_amount_kurus"]), b.get("actor", "kullanici"), note=b.get("note", ""), currency=b.get("currency", "")), True),
                    "v2/overdue": (lambda s, b: followup.overdue_and_escalation(s), False),
                    "v2/closing-readiness": (lambda s, b: closing_mod.closing_readiness(s, b["company"], b["period_end"]), False),
                    "v2/whatif": (lambda s, b: whatif.simulate_whatif(s, b["base_run_id"], b.get("overrides") or {}), False),
                    "v2/verify-chain": (lambda s, b: _verify_chain_db(db), False),
                    "v2/backup-v2": (lambda s, b: norm_store.export_backup_v2(db), False),
                    "v2/restore-v2": (lambda s, b: norm_store.restore_backup_v2(db, b.get("backup") or {}, actor=b.get("actor", "kullanici")), True),
                    "v2/today-queue": (lambda s, b: {
                        "sort_rule": "Para birimi grubu → mutlak tutar (azalan) → yaş (azalan) → tekrar bayrağı",
                        "queue": resolver.prioritize_cards(resolver.build_run_cards(s, list(s["runs"].values())[-1])) if s.get("runs") else {},
                    }, False),
                    "v2/reports-overview": (lambda s, b: _reports_overview(), False),
                    "v2/run-tests": (lambda s, b: _run_live_tests(), False),
                }
                endpoint = self.path.removeprefix("/api/")
                if endpoint not in actions:
                    self.reply({"error": "İşlem bulunamadı."}, 404)
                    return
                action, write = actions[endpoint]

                def execute(s):
                    if endpoint == "run" and body.get("template"):
                        apply_template(s, {**body, "id": body["template"]})
                    result = action(s, body)
                    return summary(result) if endpoint == "run" else result

                self.reply(transaction(db, execute, write))
            except PermissionError as error:
                self.reply({"error": str(error)}, 403)
            except (BadZipFile, InvalidFileException, ParseError, csv.Error, UnicodeError, binascii.Error):
                self.reply(
                    {"error": "Dosya okunamadı. Dosyayı .xlsx veya CSV (UTF-8 ya da Türkçe Windows kodlaması) olarak yeniden kaydedin."},
                    400,
                )
            except KeyError:
                self.reply({"error": "Formda eksik alan var. Seçimleri kontrol edin."}, 400)
            except (ValueError, TypeError) as error:
                self.reply({"error": str(error)}, 400)

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Muhasebe Çalışma Alanı · Cari Ekstre Mutabakatı")
    parser.add_argument("--port", type=int, default=8770)
    parser.add_argument("--db", type=Path, default=ROOT / "data" / "pilot.sqlite3")
    parser.add_argument("--open", action="store_true", help="Yerel adresi varsayılan tarayıcıda aç")
    args = parser.parse_args()
    saved = backup_database(args.db)
    if saved:
        print(f"Otomatik yedek: {saved}", flush=True)
    with create_server(args.port, args.db) as server:
        url = f"http://127.0.0.1:{server.server_port}"
        print(f"Cari Ekstre Mutabakatı · {url}", flush=True)
        if args.open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
