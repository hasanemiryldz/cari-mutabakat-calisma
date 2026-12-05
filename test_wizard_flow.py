"""End-to-end verification of the simplified 4-step reconciliation email wizard:
Results -> Email text (edit) -> Recipient (complete missing / pick among multiple / test mode) -> Send (test SMTP only)
and UI contract checks (stepper, single questions, Settings & Email Tracking separation).
"""

from __future__ import annotations

import base64
import email
from email import policy
import json
from pathlib import Path
import socketserver
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app import ROOT, create_server

WIZARD_INBOX: list[tuple[list[str], email.message.EmailMessage]] = []


class FakeWizardSMTP(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        write = lambda text: self.wfile.write((text + "\r\n").encode())
        write("220 fake-wizard-smtp")
        data, lines, rcpt = False, [], []
        while True:
            line = self.rfile.readline()
            if not line:
                return
            if data:
                if line == b".\r\n":
                    data = False
                    WIZARD_INBOX.append((list(rcpt), email.message_from_bytes(b"".join(lines), policy=policy.default)))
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


class WizardFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        WIZARD_INBOX.clear()
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "wizard.sqlite3"
        self.server = create_server(0, self.db)
        Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (self.server.shutdown(), self.server.server_close()))
        self.smtp = socketserver.ThreadingTCPServer(("127.0.0.1", 0), FakeWizardSMTP)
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

    def _seed_results(self) -> dict:
        ids = {}
        for role, fname in (("a", "ORNEK-kaynak-A.csv"), ("b", "ORNEK-kaynak-B.csv")):
            raw = (ROOT / "examples" / fname).read_bytes()
            body = {
                "name": fname, "data": base64.b64encode(raw).decode(),
                "kind": "movement", "measure": "net", "heading": 1,
                "date_field": "date", "example": True, "sheet": None,
            }
            prev = self.call("preview", body)
            body["mapping"] = {k: prev["header"].index(v) for k, v in self.config["fields"].items() if v in prev["header"]}
            ids[role] = self.call("import", body)["id"]
        run = self.call("run", {
            "a": ids["a"], "b": ids["b"],
            "start": "2026-10-01", "end": "2026-10-31",
            "a_start": "2026-10-01", "a_end": "2026-10-31",
            "b_start": "2026-10-01", "b_end": "2026-10-31",
            "sign": "debit", "opening": "exclude", "bucket": "month",
            "group": "both", "company": "Örnek Şirket", "confirm": True,
            "tolerance": "0", "tax_scope": "Örnek",
        })
        return self.call("result", {"id": run["id"]})

    def test_wizard_results_draft_edit_recipient_back_and_test_send(self) -> None:
        # 1. Start from Results
        run = self._seed_results()
        by_tok = {r["token"]: r for r in run["results"]}
        diff_row = by_tok["0011111111 / 0001"]
        self.assertEqual(diff_row["result"], "Tutar farkı")

        # Configure SMTP in Test Mode WITHOUT test_to yet (to verify missing test_to guard)
        self.call("mail-settings", {
            "host": "127.0.0.1",
            "port": self.smtp.server_address[1],
            "security": "none",
            "from_email": "muhasebe@ornek.test",
            "from_name": "Örnek Muhasebe",
            "test_mode": True,
            "test_to": "",
        })

        # 2. Step 2 (E-posta metni): preview loads pre-filled neutral Turkish draft immediately
        pv = self.call("mail-preview", {"run": run["id"], "id": diff_row["id"]})
        self.assertEqual(pv["kind"], "diff")
        self.assertEqual(pv["title"], diff_row["title"])
        self.assertIn("MUTABAKAT ÖZETİ", pv["body"])
        self.assertIn("DEĞERLENDİRME", pv["body"])
        self.assertNotIn("hatalı kaydı", pv["body"])  # neutral tone, never blames counterparty
        self.assertEqual(pv["to"], [])
        self.assertEqual(pv["attachments"], ["mutabakat-fark-ekstresi.xlsx", "mutabakat-fark-ekstresi.pdf"])
        self.assertTrue(pv["test_mode"])
        self.assertEqual(pv["test_to"], "")

        # 3. Step 3 (Alıcı): complete missing approved contact + add second contact for multi-contact choice
        self.call("mail-contact", {
            "company": pv["company"],
            "name": pv["token"],
            "contacts_list": [{"person": "Ayşe Hanım", "role": "Muhasebe", "email": "ayse@karsi.test", "approved": True}],
            "actor": "hasan",
        })
        self.call("mail-contact", {
            "company": pv["company"],
            "name": pv["token"],
            "contacts_list": [{"person": "Mehmet Bey", "role": "Finans", "email": "mehmet@karsi.test", "approved": True}],
            "append": True,
            "actor": "hasan",
        })
        pv2 = self.call("mail-preview", {"run": run["id"], "id": diff_row["id"]})
        self.assertEqual(sorted(pv2["to"]), ["ayse@karsi.test", "mehmet@karsi.test"])
        self.assertEqual(len(pv2["contacts"]), 2)

        # Prepare draft and save user's edited subject/body + chosen single recipient among multiple approved
        prep = self.call("mail-prepare", {"run": run["id"], "ids": [diff_row["id"]], "actor": "hasan", "role": "hazirlayan"})
        self.assertEqual(prep["drafts"], 1)
        draft_id = prep["draft_ids"][0]

        # Approved-recipient rule: trying to send to an unapproved email MUST fail (400)
        self.call("mail-item", {
            "id": draft_id, "action": "edit",
            "subject": "Düzenlenen Konu", "body": "Düzenlenen kısa ve nazik mesaj.",
            "to": ["izinsiz@disari.test"], "actor": "hasan",
        }, code=400)

        # Valid edit selecting only Mehmet Bey from the 2 approved contacts
        self.call("mail-item", {
            "id": draft_id, "action": "edit",
            "subject": "Örnek Şirket – Ekim 2026 Mutabakat Farkı",
            "body": "Sayın yetkili, tutar farkını birlikte kontrol etmemizi rica ederiz.",
            "to": ["mehmet@karsi.test"],
            "actor": "hasan",
        })

        # Going back & re-fetching preview preserves edited subject, body, and selected recipient
        pv_back = self.call("mail-preview", {"run": run["id"], "id": diff_row["id"]})
        self.assertIsNotNone(pv_back["existing_draft"])
        self.assertTrue(pv_back["existing_draft"]["edited"])
        self.assertEqual(pv_back["existing_draft"]["subject"], "Örnek Şirket – Ekim 2026 Mutabakat Farkı")
        self.assertEqual(pv_back["existing_draft"]["to"], ["mehmet@karsi.test"])

        # 4. Step 4 (Gönderim): sending without test_to while test_mode=True MUST fail cleanly
        self.call("mail-send", {"ids": [draft_id], "actor": "hasan"}, code=400)

        # Complete test_to (Step 3 inline completion) and verify dual-approval rule
        self.call("mail-settings", {"test_mode": True, "test_to": "test-ben@ornek.test", "require_approver": True})
        self.call("mail-send", {"ids": [draft_id], "actor": "hasan"}, code=400)  # not approved yet
        self.call("mail-item", {"id": draft_id, "action": "approve", "actor": "hasan", "role": "onaylayan"}, code=400)  # self-approve blocked
        self.call("mail-item", {"id": draft_id, "action": "approve", "actor": "mudur", "role": "onaylayan"})

        # Send in Test Mode -> goes ONLY to test-ben@ornek.test, NEVER to mehmet@karsi.test or ayse@karsi.test!
        sent = self.call("mail-send", {"ids": [draft_id], "actor": "hasan"})
        self.assertEqual(sent["sent"], 1)
        self.assertTrue(sent["test"])
        self.assertEqual(len(WIZARD_INBOX), 1)
        rcpts, msg = WIZARD_INBOX[0]
        self.assertEqual(rcpts, ["test-ben@ornek.test"])
        self.assertNotIn("mehmet@karsi.test", rcpts)
        self.assertNotIn("ayse@karsi.test", rcpts)
        self.assertTrue(msg["Subject"].startswith("[TEST] Örnek Şirket"))
        att_names = [part.get_filename() for part in msg.iter_attachments()]
        self.assertIn("mutabakat-fark-ekstresi.xlsx", att_names)
        self.assertIn("mutabakat-fark-ekstresi.pdf", att_names)

    def test_ui_surface_contains_wizard_stepper_and_separated_sections(self) -> None:
        index_html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        mail_js = (ROOT / "web" / "mail.js").read_text(encoding="utf-8")
        v2_js = (ROOT / "web" / "v2_ui.js").read_text(encoding="utf-8")

        # 4-step progress indicator & primary CTA on Results
        self.assertIn("wizard-stepper", index_html)
        self.assertIn("İleri: E-postayı hazırla", index_html)
        self.assertIn("E-posta Takibi", index_html)
        self.assertIn("Ayarlar", index_html)

        # Single-question prompts in wizard steps
        self.assertIn("E-posta metni uygun mu?", mail_js)
        self.assertIn("Bu e-posta kime gönderilsin?", mail_js)
        self.assertIn("E-postayı göndermek istiyor musunuz?", mail_js)
        self.assertIn("E-postayı gönder", mail_js)

        # Settings & Email Tracking separation
        self.assertIn("renderMailTrackingSection", v2_js)
        self.assertIn("renderMailSettingsSection", v2_js)

        # Plain Turkish & novice-friendly UX checks
        ui_js = (ROOT / "web" / "ui.js").read_text(encoding="utf-8")
        mvp_js = (ROOT / "web" / "mvp.js").read_text(encoding="utf-8")
        self.assertIn("Bizim kayıtlarımız", index_html)
        self.assertIn("Karşı tarafın kayıtları", index_html)
        self.assertIn("Dosyaları karşılaştır", index_html)
        self.assertIn("Örnekle dene", index_html)
        self.assertIn("Farkı incele", mvp_js)
        self.assertIn("Yanıtı hazırla", mvp_js)
        self.assertIn("Konu ve metni kopyala", mail_js)
        self.assertIn("1. Ne bulundu?", v2_js)
        self.assertIn("2. Hangi kayıtlar bunu gösteriyor?", v2_js)
        self.assertIn("3. Ne henüz doğrulanmadı?", v2_js)
        self.assertIn("4. Şimdi ne yapılabilir?", v2_js)
        self.assertIn("Bu farkı açıkla", v2_js)
        self.assertIn("Kaynağı gör", v2_js)
        self.assertIn("İncelenmeli", ui_js)
        self.assertIn("Bilgi bekleniyor", ui_js)
        self.assertIn("Doğrulandı", ui_js)


if __name__ == "__main__":
    unittest.main()
