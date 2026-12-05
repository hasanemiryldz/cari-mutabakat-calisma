"""Mutabakat e-postası: taslak, test modu, gerçek gönderim, otomatik mod ve hata yolları (sahte SMTP ile)."""
import base64
import email
import json
import socketserver
from email import policy
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import unittest

from app import ROOT, create_server

INBOX = []


class FakeSMTP(socketserver.StreamRequestHandler):
    def handle(self):
        write = lambda text: self.wfile.write((text + "\r\n").encode())
        write("220 fake")
        data, lines, rcpt = False, [], []
        while True:
            line = self.rfile.readline()
            if not line:
                return
            if data:
                if line == b".\r\n":
                    data = False
                    INBOX.append((list(rcpt), email.message_from_bytes(b"".join(lines), policy=policy.default)))
                    lines, rcpt = [], []
                    write("250 ok")
                else:
                    lines.append(line)
                continue
            command = line.decode().strip()
            upper = command.upper()
            if upper.startswith(("EHLO", "HELO", "MAIL", "RSET", "NOOP")):
                write("250 ok")
            elif upper.startswith("RCPT"):
                address = command.split(":", 1)[1].strip().strip("<>")
                if address.startswith("reject@"):
                    write("550 mailbox unavailable")
                else:
                    rcpt.append(address)
                    write("250 ok")
            elif upper == "DATA":
                data = True
                write("354 go")
            elif upper == "QUIT":
                write("221 bye")
                return


class MailFlow(unittest.TestCase):
    def setUp(self):
        INBOX.clear()
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.server = create_server(0, Path(work.name) / "mail.sqlite3")
        Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (self.server.shutdown(), self.server.server_close()))
        self.smtp = socketserver.ThreadingTCPServer(("127.0.0.1", 0), FakeSMTP)
        Thread(target=self.smtp.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (self.smtp.shutdown(), self.smtp.server_close()))
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.config = self.call("config")

    def call(self, path, body=None, code=200):
        headers = {"X-Kontrol-Token": self.config["token"]} if body is not None else {}
        request = Request(self.url + "/api/" + path, json.dumps(body).encode() if body is not None else None, headers)
        try:
            result = urlopen(request, timeout=10)
        except HTTPError as error:
            result = error
        with result:
            content = result.read()
            self.assertEqual(result.code, code, content[:600])
            return json.loads(content)

    def source(self, name):
        raw = (ROOT / "examples" / name).read_bytes()
        body = {"name": name, "data": base64.b64encode(raw).decode(), "kind": "movement", "measure": "net", "heading": 1,
                "date_field": "date", "example": True, "sheet": None}
        preview = self.call("preview", body)
        body["mapping"] = {k: preview["header"].index(v) for k, v in self.config["fields"].items() if v in preview["header"]}
        return self.call("import", body)["id"]

    def run_control(self, **change):
        a, b = self.source("ORNEK-kaynak-A.csv"), self.source("ORNEK-kaynak-B.csv")
        params = {"a": a, "b": b, "start": "2026-10-01", "end": "2026-10-31", "a_start": "2026-10-01", "a_end": "2026-10-31",
                  "b_start": "2026-10-01", "b_end": "2026-10-31", "sign": "debit", "opening": "exclude", "bucket": "month",
                  "group": "both", "company": "Örnek Şirket", "confirm": True, "tolerance": "0", "tax_scope": "Örnek", **change}
        run = self.call("run", params)
        return self.call("result", {"id": run["id"]})

    def configure(self, **change):
        settings = {"host": "127.0.0.1", "port": self.smtp.server_address[1], "security": "none", "from_email": "muhasebe@ornek.test",
                    "from_name": "Örnek Şirket Muhasebe", "test_mode": True, "test_to": "ben@ornek.test", "mode": "review",
                    "cc": "", "signature": "Örnek Şirket Muhasebe", **change}
        return self.call("mail-settings", settings)

    def _body_text(self, msg):
        if msg.is_multipart():
            return msg.get_body(preferencelist=("plain",)).get_content()
        return msg.get_content()

    def test_review_flow_test_mode_real_send_and_follow(self):
        run = self.run_control()
        by = {r["token"]: r for r in run["results"]}
        match, diff = by["0011111111 / 0002"], by["0011111111 / 0001"]
        self.assertEqual((match["result"], diff["result"]), ("Eşleşti", "Tutar farkı"))
        self.configure()
        first = self.call("mail-prepare", {"run": run["id"]})
        eligible = [r for r in run["results"] if r["result"] in ("Eşleşti", "Tolerans içi", "Tutar farkı", "Yalnız A kaynağında", "Yalnız B kaynağında")]
        self.assertEqual((first["drafts"], first["blocked"]), (0, len(eligible)))
        self.assertTrue(any(s["result"] in ("Belirsiz eşleşme", "Kapsam karşılaştırılamıyor") for s in first["skipped"]))
        for token, address in (("0011111111 / 0002", "mutabik@cari.test"), ("0011111111 / 0001", "fark@cari.test, muhasebe@cari.test")):
            self.call("mail-contact", {"company": "Örnek Şirket", "name": token, "emails": address})
        drafts = self.call("mail-prepare", {"run": run["id"]})
        self.assertEqual(drafts["drafts"], 2)
        outbox = {i["title"] + i["kind"]: i for i in self.call("mail-state", {})["outbox"] if i["status"] == "Taslak"}
        mutabik = next(i for i in outbox.values() if i["kind"] == "match")
        fark = next(i for i in outbox.values() if i["kind"] == "diff")
        self.assertIn("mutabıkız", mutabik["subject"])
        self.assertIn("200,00 TRY (borçlu)", mutabik["body"])
        self.assertIn("50,00 TRY", fark["body"])
        self.assertIn("700,00 TRY (borçlu)", fark["body"])
        self.assertIn("650,00 TRY (borçlu)", fark["body"])
        self.assertIn("A-02", fark["body"])
        self.assertIn("MUTABAKAT ÖZETİ", fark["body"])
        self.assertIn("farkın tamamını açıklamaktadır", fark["body"])
        pv = self.call("mail-preview", {"run": run["id"], "id": diff["id"]})
        self.assertEqual((pv["body"], pv["to"]), (fark["body"], ["fark@cari.test", "muhasebe@cari.test"]))
        sent = self.call("mail-send", {})
        self.assertEqual((sent["sent"], sent["failed"], sent["test"]), (2, 0, True))
        self.assertEqual({tuple(r[0]) for r in INBOX}, {("ben@ornek.test",)})
        self.assertTrue(all(m["Subject"].startswith("[TEST] ") for _, m in INBOX))
        self.assertEqual(self.call("state")["runs"][0]["count"], len(run["results"]))
        self.assertEqual(self.call("detail", {"run": run["id"], "id": diff["id"]})["tracking"], {})
        INBOX.clear()
        self.configure(test_mode=False, cc="denetim@ornek.test")
        self.assertEqual(self.call("mail-send", {})["sent"], 2)
        self.assertEqual({tuple(sorted(r[0])) for r in INBOX},
                         {("denetim@ornek.test", "mutabik@cari.test"), ("denetim@ornek.test", "fark@cari.test", "muhasebe@cari.test")})
        self.assertEqual(self.call("mail-send", {})["sent"], 0)
        INBOX.clear()
        again = self.call("mail-prepare", {"run": run["id"]})
        self.assertEqual(again["kept"], 2)
        self.assertEqual(self.call("detail", {"run": run["id"], "id": diff["id"]})["tracking"]["status"], "Açıklama veya belge bekleniyor")
        item = next(i for i in self.call("mail-state", {})["outbox"] if i["kind"] == "diff" and i["status"] == "Gönderildi")
        self.call("mail-item", {"id": item["id"], "action": "reply", "reply": "Karşı taraf itiraz etti", "note": "Belge A-02 iade edilecek"})
        self.assertEqual(self.call("mail-item", {"id": item["id"], "action": "discard"}, code=400)["error"][:11], "Gönderilmiş")

    def test_delivery_error_is_recorded_and_secret_never_saved(self):
        run = self.run_control(group="title")
        self.configure(password="çok-gizli-sifre", user="", test_mode=False)
        self.call("mail-contact", {"company": "Örnek Şirket", "name": "Deniz Ltd", "emails": "reject@cari.test"})
        self.call("mail-prepare", {"run": run["id"]})
        result = self.call("mail-send", {})
        self.assertEqual((result["sent"], result["failed"]), (0, 1))
        failed = next(i for i in self.call("mail-state", {})["outbox"] if i["status"] == "Hata")
        self.assertIn("550", failed["reason"])
        backup = json.dumps(self.call("backup", {}), ensure_ascii=False)
        self.assertNotIn("çok-gizli-sifre", backup)
        self.assertTrue(self.call("mail-state", {})["password_set"])

    def test_guards(self):
        run = self.run_control()
        self.call("mail-prepare", {"run": run["id"]})
        self.assertIn("SMTP", self.call("mail-send", {}, code=400)["error"])
        self.call("mail-settings", {"mode": "auto", "test_mode": True}, code=400)
        self.call("mail-contact", {"company": "Örnek Şirket", "name": "X", "emails": "geçersiz"}, code=400)
        self.call("mail-template", {"match_subject": "{{olmayan}}", "match_body": "a", "diff_subject": "b", "diff_body": "c"}, code=400)
        self.configure(test_to="")
        self.assertIn("test alıcısı", self.call("mail-send", {}, code=400)["error"])
        self.call("mail-settings", {"host": "", "from_email": "", "test_mode": False}, code=400)

    def test_auto_mode_tolerance_note_and_bulk_contacts(self):
        run = self.run_control(group="both", tolerance="100")
        self.assertTrue({r["result"] for r in run["results"] if r["token"].startswith("0011111111")} <= {"Eşleşti", "Tolerans içi"})
        bulk = self.call("mail-contact", {"company": "Örnek Şirket", "bulk": "0011111111 / 0001;a@cari.test\n0011111111 / 0002;b@cari.test;\nhatalı satır"})
        self.assertEqual(bulk["saved"], 2)
        self.assertEqual(len(bulk["errors"]), 1)
        self.configure(mode="auto", auto_ack=True)
        result = self.call("mail-prepare", {"run": run["id"], "send": True})
        self.assertEqual(result["delivery"]["sent"], 2)
        bodies = [self._body_text(m) for _, m in INBOX]
        self.assertTrue(any("mutabakat toleransı içindedir" in b for b in bodies))

    def test_page_assets(self):
        for path in ("/", "/mail.js"):
            with urlopen(self.url + path) as response:
                self.assertEqual(response.code, 200)


if __name__ == "__main__":
    unittest.main()
