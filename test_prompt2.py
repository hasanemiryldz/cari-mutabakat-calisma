"""Prompt 2 TDD acceptance tests:
1. Signed reply token (disabled locally by default, enabled when hosted_reply_enabled=True) + never auto-closes
2. IMAP In-Reply-To matching -> suggestion only -> human approval required -> never auto-closes finding
3. N-day overdue reminders + assignee task list
4. Diff XLSX + PDF statement attachments on 'mutabık değiliz' emails
5. VKN/Account keyed multi-contact directory + EN/TR language + per-email approval
6. Normalized SQLite tables migration for contacts, outbox, and mail events
7. Maker-checker ('hazirlayan' / 'onaylayan') audit trail with source version & body hash
8. ERP import templates (Logo, Mikro, Netsis, Zirve, Paraşüt) + real sample file tests on Logo, Mikro, Netsis
9. Weekly pilot metrics from real events (response rate, response duration, verified closed count, rejected alias count)
10. KVKK PII retention, erasure, access log, and SPF/DKIM/DMARC warning
"""

from __future__ import annotations

import base64
from contextlib import closing
from datetime import date
import email
from email import policy
import json
from pathlib import Path
import socketserver
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app import ROOT, create_server
import erp_templates
import mailer

SENT_BOX: list[tuple[list[str], email.message.EmailMessage]] = []


class FakeSMTP2(socketserver.StreamRequestHandler):
    def handle(self):
        write = lambda t: self.wfile.write((t + "\r\n").encode())
        write("220 fake")
        data, lines, rcpt = False, [], []
        while True:
            line = self.rfile.readline()
            if not line:
                return
            if data:
                if line == b".\r\n":
                    data = False
                    SENT_BOX.append((list(rcpt), email.message_from_bytes(b"".join(lines), policy=policy.default)))
                    lines, rcpt = [], []
                    write("250 ok")
                else:
                    lines.append(line)
                continue
            cmd = line.decode().strip()
            up = cmd.upper()
            if up.startswith(("EHLO", "HELO", "MAIL", "RSET", "NOOP")):
                write("250 ok")
            elif up.startswith("RCPT"):
                rcpt.append(cmd.split(":", 1)[1].strip().strip("<>"))
                write("250 ok")
            elif up == "DATA":
                data = True
                write("354 go")
            elif up == "QUIT":
                write("221 bye")
                return


class Prompt2AcceptanceTests(unittest.TestCase):
    def setUp(self):
        SENT_BOX.clear()
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "p2.sqlite3"
        self.server = create_server(0, self.db)
        Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (self.server.shutdown(), self.server.server_close()))
        self.smtp = socketserver.ThreadingTCPServer(("127.0.0.1", 0), FakeSMTP2)
        Thread(target=self.smtp.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (self.smtp.shutdown(), self.smtp.server_close()))
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.config = self.call("config")

    def call(self, path: str, body: dict | None = None, code: int = 200) -> dict:
        headers = {"Content-Type": "application/json", "X-Kontrol-Token": self.config["token"]} if body is not None else {}
        req = Request(self.url + "/api/" + path, json.dumps(body).encode() if body is not None else None, headers)
        try:
            res = urlopen(req, timeout=10)
        except HTTPError as err:
            res = err
        with res:
            raw = res.read()
            self.assertEqual(res.code, code, raw[:600])
            return json.loads(raw)

    def _seed_run(self) -> dict:
        for role, fname in (("a", "ORNEK-kaynak-A.csv"), ("b", "ORNEK-kaynak-B.csv")):
            raw = (ROOT / "examples" / fname).read_bytes()
            body = {"name": fname, "data": base64.b64encode(raw).decode(), "kind": "movement", "measure": "net",
                    "heading": 1, "date_field": "date", "example": True, "sheet": None}
            prev = self.call("preview", body)
            body["mapping"] = {k: prev["header"].index(v) for k, v in self.config["fields"].items() if v in prev["header"]}
            rid = self.call("import", body)["id"]
            if role == "a":
                a_id = rid
            else:
                b_id = rid
        run = self.call("run", {
            "a": a_id, "b": b_id, "start": "2026-10-01", "end": "2026-10-31",
            "a_start": "2026-10-01", "a_end": "2026-10-31", "b_start": "2026-10-01", "b_end": "2026-10-31",
            "sign": "debit", "opening": "exclude", "bucket": "month", "group": "both",
            "company": "Örnek Şirket", "confirm": True, "tolerance": "0", "tax_scope": "Örnek",
        })
        return self.call("result", {"id": run["id"]})

    def test_attachments_vkn_contacts_english_and_maker_checker_audit(self):
        run = self._seed_run()
        self.call("mail-settings", {
            "host": "127.0.0.1", "port": self.smtp.server_address[1], "security": "none",
            "from_email": "muhasebe@ornek.test", "from_name": "Örnek Muhasebe",
            "test_mode": False, "mode": "review", "require_approver": True, "attach_diff_files": True,
        })
        # Multi-contact by tax_id/account key with English language & per-email approval
        self.call("mail-contact", {
            "company": "Örnek Şirket", "name": "0011111111 / 0001", "tax_id": "0011111111", "account": "0001",
            "language": "en",
            "contacts_list": [
                {"person": "Alice", "email": "alice@cari.test", "approved": True},
                {"person": "Bob", "email": "unapproved@cari.test", "approved": False},
            ],
        })
        prep = self.call("mail-prepare", {"run": run["id"], "actor": "uzman1", "role": "hazirlayan"})
        self.assertEqual(prep["drafts"], 1)
        item = next(i for i in self.call("mail-state", {})["outbox"] if i["status"] == "Taslak")
        # Only approved contact email is included, in English!
        self.assertEqual(item["to"], ["alice@cari.test"])
        self.assertIn("reconciliation", item["subject"].lower())

        # Sending without approver fails when require_approver=True
        self.call("mail-send", {"ids": [item["id"]], "actor": "uzman1", "role": "hazirlayan"}, code=400)
        # Same actor cannot self-approve
        self.call("mail-item", {"id": item["id"], "action": "approve", "actor": "uzman1", "role": "onaylayan"}, code=400)
        # Distinct 'onaylayan' approves -> send succeeds!
        self.call("mail-item", {"id": item["id"], "action": "approve", "actor": "mudur1", "role": "onaylayan"})
        sent = self.call("mail-send", {"ids": [item["id"]], "actor": "mudur1", "role": "onaylayan"})
        self.assertEqual(sent["sent"], 1)

        # Verify XLSX and PDF attachments on the diff email
        _, msg = SENT_BOX[0]
        att_names = [att.get_filename() for att in msg.iter_attachments()]
        self.assertTrue(any(n and n.endswith(".xlsx") for n in att_names), att_names)
        self.assertTrue(any(n and n.endswith(".pdf") for n in att_names), att_names)

        # Verify audit trail includes actor, role, source_digests, and body_sha256
        state_data = self.call("state")
        mail_audits = [e for e in state_data["audit_log"] if e["entity"] == "mail"]
        self.assertTrue(any("body_sha256=" in e["detail"] and "mudur1" in e["actor"] for e in mail_audits))

    def test_signed_reply_link_and_imap_suggestion_require_human_approval(self):
        run = self._seed_run()
        # Local default: hosted_reply_enabled is False -> public reply rejected
        self.call("mail-public-reply", {"token": "fake", "decision": "mutabik"}, code=403)

        self.call("mail-settings", {
            "host": "127.0.0.1", "port": self.smtp.server_address[1], "security": "none",
            "from_email": "muhasebe@ornek.test", "test_mode": False, "mode": "review",
            "hosted_reply_enabled": True, "hosted_base_url": "https://mutabakat.ornek.test",
        })
        self.call("mail-contact", {"company": "Örnek Şirket", "name": "0011111111 / 0001", "emails": "fark@cari.test"})
        self.call("mail-prepare", {"run": run["id"]})
        self.call("mail-send", {})
        out = next(i for i in self.call("mail-state", {})["outbox"] if i["status"] == "Gönderildi")
        msg_id = out["message_id"]
        reply_token = out["reply_token"]
        self.assertTrue(reply_token)

        # 1. Signed reply link with tampered token -> 400
        self.call("mail-public-reply", {"token": reply_token + "x", "decision": "itiraz", "note": "Fatura eksik"}, code=400)
        # Valid signed reply link -> records pending/counterparty reply WITHOUT closing finding
        pub = self.call("mail-public-reply", {"token": reply_token, "decision": "itiraz", "note": "A-02 bize ulaşmadı"})
        self.assertTrue(pub["ok"])
        det = self.call("detail", {"run": run["id"], "id": out["row"]})
        self.assertNotEqual(det["tracking"].get("status"), "Açıklandı veya kapatıldı")

        # 2. Inbound email matching by In-Reply-To -> creates SUGGESTION ONLY until human approves!
        raw_reply = (
            f"From: fark@cari.test\r\nTo: muhasebe@ornek.test\r\n"
            f"Subject: Re: Mutabakat\r\nIn-Reply-To: {msg_id}\r\n\r\n"
            f"Merhaba, mutabıkız, bakiyemiz uyumludur.\r\n"
        ).encode("utf-8")
        matched = self.call("mail-ingest-raw", {"raw_messages": [base64.b64encode(raw_reply).decode()]})
        self.assertEqual(matched["matched"], 1)
        out_after = next(i for i in self.call("mail-state", {})["outbox"] if i["id"] == out["id"])
        self.assertEqual(out_after["suggested_reply"]["classification"], "Karşı taraf mutabık")
        # Reply status is NOT changed until human approves!
        self.assertNotEqual(out_after["reply"], "Karşı taraf mutabık")

        self.call("mail-item", {"id": out["id"], "action": "approve-suggestion", "actor": "uzman1"})
        out_approved = next(i for i in self.call("mail-state", {})["outbox"] if i["id"] == out["id"])
        self.assertEqual(out_approved["reply"], "Karşı taraf mutabık")
        # Even after approving email reply, finding is NEVER auto-closed!
        det2 = self.call("detail", {"run": run["id"], "id": out["row"]})
        self.assertNotEqual(det2["tracking"].get("status"), "Açıklandı veya kapatıldı")

    def test_reminders_weekly_metrics_kvkk_and_sqlite_table_migration(self):
        run = self._seed_run()
        self.call("mail-settings", {
            "host": "127.0.0.1", "port": self.smtp.server_address[1], "security": "none",
            "from_email": "muhasebe@ornek.test", "test_mode": False, "mode": "review",
            "reply_days": 5, "retention_days": 30,
        })
        mstate = self.call("mail-state", {})
        # SPF/DKIM/DMARC advisory present
        self.assertIn("SPF", mstate["deliverability_notice"])
        self.assertIn("DKIM", mstate["deliverability_notice"])
        self.assertIn("DMARC", mstate["deliverability_notice"])

        self.call("mail-contact", {"company": "Örnek Şirket", "name": "0011111111 / 0001", "emails": "kisi@cari.test"})
        self.call("mail-prepare", {"run": run["id"]})
        self.call("mail-send", {})

        # N-day overdue reminder draft (injectable as_of 10 days in the future)
        future_iso = "2099-01-15"
        rem = self.call("mail-reminders", {"as_of": future_iso})
        self.assertGreaterEqual(rem["overdue_count"], 1)
        self.assertGreaterEqual(rem["reminder_drafts"], 1)

        # Weekly pilot metrics computed from real events
        metrics = self.call("mail-weekly-metrics", {})
        self.assertEqual(metrics["emails_sent"], 1)
        self.assertIn("response_rate_pct", metrics)

        # Normalized SQLite table migration for contacts, outbox, and events
        mig = self.call("mail-migrate-db", {})
        self.assertGreaterEqual(mig["contacts_migrated"], 1)
        self.assertGreaterEqual(mig["outbox_migrated"], 1)
        with closing(sqlite3.connect(self.db)) as conn:
            c_cnt = conn.execute("SELECT COUNT(*) FROM mail_contacts").fetchone()[0]
            o_cnt = conn.execute("SELECT COUNT(*) FROM mail_outbox").fetchone()[0]
            self.assertGreaterEqual(c_cnt, 1)
            self.assertGreaterEqual(o_cnt, 1)

        # KVKK PII erasure & access log
        erased = self.call("mail-kvkk-erase", {"company": "Örnek Şirket", "name": "0011111111 / 0001", "actor": "kvkk_sorumlusu"})
        self.assertTrue(erased["erased"])
        mstate2 = self.call("mail-state", {})
        self.assertEqual(len(mstate2["contacts"]), 0)
        self.assertTrue(any(l["action"] == "kvkk_silme" for l in mstate2["pii_access_log"]))

    def test_erp_templates_logo_mikro_netsis_zirve_parasut(self):
        profiles = erp_templates.list_erp_profiles()
        names = {p["id"] for p in profiles}
        self.assertEqual(names, {"logo", "mikro", "netsis", "zirve", "parasut"})

        # End-to-end import + compare test with realistic sample files for first 3 systems (Logo, Mikro, Netsis)
        for erp_id in ("logo", "mikro", "netsis"):
            sample_a, sample_b = erp_templates.generate_erp_sample_pair(erp_id)
            det_a = erp_templates.detect_erp_and_map(sample_a["header"])
            self.assertEqual(det_a["erp_id"], erp_id)
            imp_a = self.call("import", {
                "name": sample_a["name"], "data": sample_a["data_b64"], "kind": "movement", "measure": "net",
                "heading": 1, "date_field": "date", "mapping": det_a["mapping"], "example": True,
            })
            imp_b = self.call("import", {
                "name": sample_b["name"], "data": sample_b["data_b64"], "kind": "movement", "measure": "net",
                "heading": 1, "date_field": "date", "mapping": det_a["mapping"], "example": True,
            })
            run = self.call("run", {
                "a": imp_a["id"], "b": imp_b["id"], "start": "2026-10-01", "end": "2026-10-31",
                "a_start": "2026-10-01", "a_end": "2026-10-31", "b_start": "2026-10-01", "b_end": "2026-10-31",
                "sign": "debit", "opening": "none", "bucket": "month", "group": "account",
                "company": f"Test {erp_id.upper()}", "confirm": True, "tolerance": "0", "tax_scope": "ERP",
            })
            res = self.call("result", {"id": run["id"]})
            self.assertGreaterEqual(len(res["results"]), 2, erp_id)


if __name__ == "__main__":
    unittest.main(verbosity=2)
