"""Mutabakat e-postaları (Prompt 1 + Prompt 2):
- Deterministik metin üretimi (TR / EN), cari rehberi (VKN / cari kod / çoklu yetkili / onay durumu)
- Fark ekstresi XLSX + PDF eki
- SMTP gönderimi (SQLite yazma işlemi dışında, şifre yalnızca ortam değişkeni veya süreç belleğinde)
- İmzalı yanıt bağlantısı (yerel sürümde varsayılan kapalı) + IMAP In-Reply-To yanıt önerisi (insan onayı zorunlu, asla otomatik kapatmaz)
- N gün gecikenler için hatırlatma taslağı, çift göz onayı (hazirlayan / onaylayan), haftalık pilot metrikleri ve KVKK uyumu.
"""

from __future__ import annotations

import base64
from contextlib import closing
from datetime import date, datetime, timedelta
import email
from email import policy
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
import hashlib
import hmac
import imaplib
from io import BytesIO
import json
import os
import re
import secrets
import smtplib
import sqlite3
import ssl
from typing import Any

from PIL import Image, ImageDraw
import xlsxwriter

from control import DIFF, MATCH, ONLY_A, ONLY_B, SINGLE, TOLERANCE, value_for
from core.parsing import safe_excel_text
from core.workspace_core import log_audit_event
from explain import explain
from sources import norm
from storage import key, now
from tracking import follow, run_of

ENV = "MUTABAKAT_SMTP_PASSWORD"
IMAP_ENV = "MUTABAKAT_IMAP_PASSWORD"
_secret = {"password": "", "imap_password": "", "hmac_key": secrets.token_hex(32)}

KINDS = {MATCH: "match", TOLERANCE: "match", DIFF: "diff", ONLY_A: "diff", ONLY_B: "diff"}
REPLIES = ["Yanıt bekleniyor", "Karşı taraf mutabık", "Karşı taraf itiraz etti"]
PLACEHOLDERS = [
    "unvan", "sirket", "donem", "para", "bizim_bakiye", "sizin_bakiye", "fark", "durum",
    "belge_listesi", "yorum", "tolerans_notu", "yanit_tarihi", "yanit_baglantisi", "imza",
]
EMAIL = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$")

DELIVERABILITY_NOTICE = (
    "Kurumsal teslim edilebilirlik uyarısı: Müşterinin kendi kurumsal SMTP sunucusu varsayılandır. "
    "Gönderen alan adınızda SPF, DKIM ve DMARC kayıtlarının tanımlı olduğundan emin olun; "
    "aksi halde mutabakat e-postaları karşı tarafın istenmeyen (spam) kutusuna düşebilir."
)

DEFAULT_SETTINGS = {
    "host": "",
    "port": 587,
    "security": "starttls",
    "user": "",
    "from_email": "",
    "from_name": "",
    "reply_to": "",
    "cc": "",
    "signature": "",
    "reply_days": 7,
    "test_mode": True,
    "test_to": "",
    "mode": "review",
    "auto_ack": False,
    "a_side": "ours",
    "max_per_send": 50,
    "attach_diff_files": True,
    "require_approver": False,
    "hosted_reply_enabled": False,
    "hosted_base_url": "",
    "imap_host": "",
    "imap_port": 993,
    "imap_user": "",
    "imap_ssl": True,
    "retention_days": 365,
}

DEFAULT_TEMPLATES = {
    "match": {
        "subject": "{{sirket}} – {{donem}} cari hesap mutabakatı: mutabıkız",
        "body": (
            "Sayın {{unvan}} yetkilisi,\n\n{{sirket}} olarak {{donem}} dönemi cari hesap mutabakatını tamamladık.\n\n"
            "MUTABAKAT ÖZETİ\n"
            "- Bizim kayıtlarımıza göre bakiye: {{bizim_bakiye}}\n"
            "- Sizin ekstrenize göre bakiye: {{sizin_bakiye}}\n"
            "- Sonuç: Mutabıkız{{tolerans_notu}}\n\n"
            "Karşılıklı teyit için bu e-postayı {{yanit_tarihi}} tarihine kadar \"Mutabıkız\" ifadesiyle "
            "yanıtlamanızı rica ederiz.{{yanit_baglantisi}}\n\nSaygılarımızla,\n{{imza}}"
        ),
    },
    "diff": {
        "subject": "{{sirket}} – {{donem}} cari hesap mutabakatı: fark bulunmaktadır",
        "body": (
            "Sayın {{unvan}} yetkilisi,\n\n{{sirket}} olarak {{donem}} dönemi cari hesap mutabakatını tamamladık; "
            "iki kayıt arasında fark tespit ettik.\n\n"
            "MUTABAKAT ÖZETİ\n"
            "- Bizim kayıtlarımıza göre bakiye: {{bizim_bakiye}}\n"
            "- Sizin ekstrenize göre bakiye: {{sizin_bakiye}}\n"
            "- Fark: {{fark}} ({{durum}})\n"
            "- Sonuç: Mutabık değiliz\n\n"
            "DEĞERLENDİRME\n{{yorum}}\n\n"
            "FARKA KONU BELGELER\n{{belge_listesi}}\n\n"
            "Farkın netleştirilebilmesi için yukarıdaki belgeleri kayıtlarınızla karşılaştırmanızı, ilgili belge veya "
            "açıklama bilgisini {{yanit_tarihi}} tarihine kadar bizimle paylaşmanızı rica ederiz."
            "{{yanit_baglantisi}}\n\nSaygılarımızla,\n{{imza}}"
        ),
    },
}

DEFAULT_TEMPLATES_EN = {
    "match": {
        "subject": "{{sirket}} – {{donem}} statement reconciliation: agreed",
        "body": (
            "Dear {{unvan}},\n\nAccording to {{sirket}} records as of {{donem}}, your account balance is "
            "{{bizim_bakiye}}, matching your statement balance of {{sizin_bakiye}}.{{tolerans_notu}}\n\n"
            "Please reply to confirm agreement by {{yanit_tarihi}}.{{yanit_baglantisi}}\n\nSincerely,\n{{imza}}"
        ),
    },
    "diff": {
        "subject": "{{sirket}} – {{donem}} statement reconciliation: discrepancy found",
        "body": (
            "Dear {{unvan}},\n\nAccording to {{sirket}} records as of {{donem}}, your balance is "
            "{{bizim_bakiye}}, whereas your statement shows {{sizin_bakiye}} (difference: {{fark}}).\n\n"
            "Items causing the discrepancy:\n{{belge_listesi}}\n\n"
            "Please review the attached statement and reply by {{yanit_tarihi}}.{{yanit_baglantisi}}\n\nSincerely,\n{{imza}}"
        ),
    },
}


def mail(state: dict[str, Any]) -> dict[str, Any]:
    box = state.setdefault("mail", {})
    settings = box.setdefault("settings", dict(DEFAULT_SETTINGS))
    for k, v in DEFAULT_SETTINGS.items():
        settings.setdefault(k, v)
    box.setdefault("templates", {k: dict(v) for k, v in DEFAULT_TEMPLATES.items()})
    box.setdefault("contacts", {})
    box.setdefault("outbox", {})
    box.setdefault("pii_access_log", [])
    return box


def password() -> str:
    return os.environ.get(ENV) or _secret["password"]


def imap_password() -> str:
    return os.environ.get(IMAP_ENV) or _secret["imap_password"]


def _hmac_secret(state: dict[str, Any]) -> bytes:
    box = mail(state)
    tok_key = box.setdefault("signing_salt", _secret["hmac_key"])
    return str(tok_key).encode("utf-8")


def make_reply_token(state: dict[str, Any], item_id: str) -> str:
    sig = hmac.new(_hmac_secret(state), item_id.encode("utf-8"), hashlib.sha256).hexdigest()[:24]
    return f"{item_id}.{sig}"


def verify_reply_token(state: dict[str, Any], token: str) -> str:
    if "." not in str(token or ""):
        raise ValueError("Geçersiz yanıt bağlantısı anahtarı.")
    item_id, sig = str(token).rsplit(".", 1)
    expected = hmac.new(_hmac_secret(state), item_id.encode("utf-8"), hashlib.sha256).hexdigest()[:24]
    if not hmac.compare_digest(sig, expected):
        raise ValueError("Yanıt bağlantısı imzası doğrulanamadı.")
    return item_id


def fmt(cents: int) -> str:
    whole, frac = divmod(abs(cents), 100)
    return ("-" if cents < 0 else "") + f"{whole:,}".replace(",", ".") + "," + f"{frac:02}"


def shown(cents: int, sign: str, currency: str, lang: str = "tr") -> str:
    if cents == 0:
        return f"{fmt(0)} {currency}"
    debtor = (cents > 0) == (sign == "debit")
    if lang == "en":
        side = "debit" if debtor else "credit"
    else:
        side = "borçlu" if debtor else "alacaklı"
    return f"{fmt(abs(cents))} {currency} ({side})"


def display_date(iso: str) -> str:
    return ".".join(reversed(str(iso)[:10].split("-")))


def render(text: str, values: dict[str, str]) -> str:
    return re.sub(r"\{\{(\w+)\}\}", lambda m: values.get(m.group(1), m.group(0)), text)


def clean_line(text: Any) -> str:
    return " ".join(str(text).split())


def emails(text: Any, limit: int = 5) -> list[str]:
    items = [x.strip() for x in re.split(r"[;,\n]", str(text or "")) if x.strip()]
    if len(items) > limit or any(not EMAIL.match(x) for x in items):
        raise ValueError("E-posta adreslerini geçerli biçimde girin (en fazla %d adres, virgülle ayırın)." % limit)
    return items


def contact_key(company: str, name: str) -> str:
    return norm(company) + "|" + norm(name)


def _find_contact(box: dict[str, Any], company: str, row: dict[str, Any]) -> dict[str, Any] | None:
    candidates = [row["token"], row["title"]]
    for part in str(row["token"]).split("/"):
        p = part.strip()
        if p:
            candidates.append(p)
    for c in candidates:
        hit = box["contacts"].get(contact_key(company, c))
        if hit:
            return hit
    # Fallback scan on tax_id / account fields stored inside contact entry
    tok_parts = {norm(p) for p in str(row["token"]).split("/") if norm(p)}
    for entry in box["contacts"].values():
        if norm(entry.get("company")) != norm(company):
            continue
        etax = norm(entry.get("tax_id"))
        eacc = norm(entry.get("account"))
        if etax and eacc:
            if etax in tok_parts and eacc in tok_parts:
                return entry
        elif (etax and etax in tok_parts) or (eacc and eacc in tok_parts):
            return entry
    return None


def _approved_emails(contact: dict[str, Any] | None) -> list[str]:
    if not contact:
        return []
    if contact.get("contacts_list"):
        return [c["email"] for c in contact["contacts_list"] if c.get("approved", True) and c.get("email")]
    return list(contact.get("emails") or [])


def _diff_doc_rows(state: dict[str, Any], run: dict[str, Any], row: dict[str, Any], ours: str, theirs: str) -> list[dict[str, Any]]:
    out = []
    sources = {r: state["sources"].get(run[r]) for r in ("a", "b") if run[r]}
    rows = {r: {x["number"]: x for x in s["rows"]} for r, s in sources.items()}

    def side(role: str, numbers: list[int]):
        if not numbers or role not in rows:
            return "", None
        item = rows[role].get(numbers[0])
        if not item:
            return "", None
        v = item["values"]
        return (v.get("document") or v.get("voucher") or ""), value_for(v, sources[role], run["spec"], role=role)

    for link in run["links"].get(row["id"], []):
        if link["result"] == MATCH:
            continue
        mine_label, mine = side(ours, link.get(ours, []))
        their_label, their = side(theirs, link.get(theirs, []))
        label = mine_label or their_label or link["document"]
        out.append({
            "document": str(label),
            "result": link["result"],
            "ours": mine,
            "theirs": their,
            "currency": row["currency"],
        })
    return out


def documents(state: dict[str, Any], run: dict[str, Any], row: dict[str, Any], ours: str, theirs: str) -> str:
    lines = []
    cur = row["currency"]
    for d in _diff_doc_rows(state, run, row, ours, theirs):
        label, mine, their = d["document"], d["ours"], d["theirs"]
        if mine is not None and their is not None:
            if d["result"] == DIFF:
                lines.append(f"- {label}: bizim kaydımız {fmt(mine)} {cur}, sizin kaydınız {fmt(their)} {cur}")
            else:
                lines.append(f"- {label}: belge eşleştirilemedi, ayrıca kontrol edilmelidir")
        elif mine is not None:
            lines.append(f"- {label}: yalnızca bizim kayıtlarımızda ({fmt(mine)} {cur})")
        elif their is not None:
            lines.append(f"- {label}: yalnızca sizin ekstrenizde ({fmt(their)} {cur})")
        else:
            lines.append(f"- {label}: belge anahtarı eksik veya yinelenen, ayrıca kontrol edilmelidir")
    if not lines:
        lines = ["- Belge bazında ayrıntı üretilemedi; dönem toplamları arasındaki farkı kontrol ediniz."]
    if len(lines) > 15:
        lines = lines[:15] + [f"- … ve {len(lines) - 15} belge daha"]
    return "\n".join(lines)


def interpret(state: dict[str, Any], run: dict[str, Any], row: dict[str, Any], ours: str) -> str:
    """Fark için kayıtlardan çıkarılan, hesaplanmış yorum. Rakamlar yalnız kontrol sonucundan gelir."""
    info = explain(state, {"run": run["id"], "id": row["id"]})
    cur, lines = row["currency"], []
    mine_key = ours
    for c in info["aday"]:
        amount = f"{fmt(abs(c['tutar']))} {cur}" if c["tutar"] is not None else ""
        name = c["belge"] or "ilgili belge"
        has_mine = bool(c[mine_key])
        if c["tur"] == "tek_tarafli_belge":
            who = "yalnızca bizim kayıtlarımızda" if has_mine else "yalnızca sizin ekstrenizde"
            hint = (
                "Ekstrenizde yer almıyorsa kaydın girilmemiş veya farklı dönemde girilmiş olabileceğini değerlendiriyoruz."
                if has_mine
                else "Bizde kayıtlı görünmüyor; belgenin bize ulaşıp ulaşmadığını kontrol edeceğiz."
            )
            lines.append(f"- {name} belgesi {who} görünüyor ({amount}). {hint}")
        elif c["tur"] == "kdv_net_brut":
            lines.append(f"- {name} belgesi iki kayıtta {amount} farklı; tutarlar KDV'li/KDV'siz girişle uyumlu görünüyor.")
        elif c["tur"] == "tutar_farki":
            lines.append(f"- {name} belgesi iki kayıtta farklı tutarla yer alıyor (fark {amount}).")
        elif c["tur"] == "yinelenen_kayit":
            lines.append(f"- {name} belgesi bir tarafta birden çok satırla kayıtlı; yinelenen veya bölünmüş kayıt olabilir.")
        elif c["tur"] == "tarih_kaymasi":
            lines.append(f"- Aynı carinin başka bir döneminde {amount} tutarında ters yönlü fark var; kayıt tarihi iki dönem arasında kaymış olabilir.")
        else:
            lines.append(f"- {name}: belge veya cari kimliği eksik olduğundan satırlar eşleştirilemedi.")
    if not lines:
        return "Fark belge bazında açıklanamadı; dönem toplamlarını birlikte gözden geçirmeyi öneriyoruz."
    unexplained = abs(info["aciklanamayan"])
    tail = (
        "Bu bulgular farkın tamamını açıklamaktadır."
        if unexplained == 0
        else f"Bu bulgular farkın {fmt(abs(info['aciklanan']))} {cur} kısmını açıklamaktadır; kalan {fmt(unexplained)} {cur} için ek inceleme gerekir."
    )
    return "\n".join(lines + [tail])


def build_diff_xlsx_bytes(company: str, row: dict[str, Any], doc_rows: list[dict[str, Any]]) -> bytes:
    buf = BytesIO()
    with xlsxwriter.Workbook(buf, {"strings_to_formulas": False, "strings_to_urls": False}) as book:
        ws = book.add_worksheet("Fark Ekstresi")
        head = book.add_format({"bold": True, "bg_color": "#14213D", "font_color": "#FFFFFF"})
        num = book.add_format({"num_format": "#,##0.00;[Red](#,##0.00)"})
        ws.write_string(0, 0, safe_excel_text(f"{company} — Cari Mutabakat Fark Ekstresi"))
        ws.write_string(1, 0, safe_excel_text(f"Cari: {row['title']} ({row['token']}) · Dönem: {row['period']} · PB: {row['currency']}"))
        ws.write_row(3, 0, ["Belge No", "Durum", "Bizim Tutar", "Karşı Tutar", "Para Birimi"], head)
        for idx, d in enumerate(doc_rows, 4):
            ws.write_string(idx, 0, safe_excel_text(d["document"]))
            ws.write_string(idx, 1, safe_excel_text(d["result"]))
            if d["ours"] is not None:
                ws.write_number(idx, 2, d["ours"] / 100, num)
            if d["theirs"] is not None:
                ws.write_number(idx, 3, d["theirs"] / 100, num)
            ws.write_string(idx, 4, safe_excel_text(d["currency"]))
    return buf.getvalue()


def build_diff_pdf_bytes(company: str, row: dict[str, Any], doc_rows: list[dict[str, Any]]) -> bytes:
    """Render a clean single-page printable PDF summary of the discrepancy items using Pillow."""
    img = Image.new("RGB", (1240, 1754), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle([(0, 0), (1240, 110)], fill=(20, 33, 61))
    draw.text((48, 40), f"{company} - Cari Mutabakat Fark Ozeti", fill=(255, 255, 255))
    y = 150
    summary_lines = [
        f"Cari: {row['title']} ({row['token']})",
        f"Donem: {row['period']} | Para Birimi: {row['currency']}",
        f"A Toplam: {fmt(row.get('a') or 0)} | B Toplam: {fmt(row.get('b') or 0)} | Fark: {fmt(row.get('delta') or 0)}",
        "-" * 90,
        "Farka Neden Olan Belgeler:",
    ]
    for line in summary_lines:
        draw.text((48, y), line, fill=(20, 33, 61))
        y += 32
    for d in doc_rows[:25]:
        o_txt = fmt(d["ours"]) if d["ours"] is not None else "-"
        t_txt = fmt(d["theirs"]) if d["theirs"] is not None else "-"
        draw.text((64, y), f"* {d['document']} ({d['result']}): Bizim={o_txt} | Karsi={t_txt} {d['currency']}", fill=(40, 40, 40))
        y += 28
    pdf_buf = BytesIO()
    img.save(pdf_buf, format="PDF", resolution=150.0)
    return pdf_buf.getvalue()


def compose(
    state: dict[str, Any],
    run: dict[str, Any],
    row: dict[str, Any],
    box: dict[str, Any],
    *,
    lang: str = "tr",
    reply_token: str = "",
) -> tuple[str, str, str]:
    settings = box["settings"]
    kind = KINDS[row["result"]]
    ours, theirs = ("a", "b") if settings["a_side"] == "ours" else ("b", "a")
    mine = row[ours] or 0
    their = row[theirs] or 0
    sign, cur = run["spec"]["sign"], row["currency"]
    delta = mine - their
    reply = date.today() + timedelta(days=int(settings["reply_days"]))
    if row["result"] in (MATCH, TOLERANCE):
        status = ""
    elif row[theirs] is None:
        status = "bu dönem için ekstrenizde kayıt görünmemektedir" if lang == "tr" else "no entries in your statement"
    elif row[ours] is None:
        status = "bu dönem için kayıtlarımızda hareket bulunmamaktadır" if lang == "tr" else "no entries in our ledger"
    else:
        status = "bakiye tutarları farklıdır" if lang == "tr" else "balances differ"

    tol_note = ""
    if delta:
        tol_note = (
            f" Aradaki {fmt(abs(delta))} {cur} tutarındaki fark mutabakat toleransı içindedir."
            if lang == "tr"
            else f" The difference of {fmt(abs(delta))} {cur} is within reconciliation tolerance."
        )
    link_note = ""
    if settings.get("hosted_reply_enabled") and settings.get("hosted_base_url") and reply_token:
        base = str(settings["hosted_base_url"]).rstrip("/")
        url = f"{base}/yanit?token={reply_token}"
        link_note = f"\nHızlı yanıt bağlantısı: {url}" if lang == "tr" else f"\nQuick reply link: {url}"

    values = {
        "unvan": clean_line(row["title"]),
        "sirket": clean_line(run["spec"]["company"]),
        "donem": display_date(row["period"]),
        "para": cur,
        "bizim_bakiye": shown(mine, sign, cur, lang=lang),
        "sizin_bakiye": shown(their, sign, cur, lang=lang),
        "fark": f"{fmt(abs(delta))} {cur}",
        "durum": status,
        "yanit_tarihi": display_date(reply.isoformat()),
        "tolerans_notu": tol_note,
        "yanit_baglantisi": link_note,
        "imza": settings["signature"] or run["spec"]["company"],
        "belge_listesi": documents(state, run, row, ours, theirs) if kind == "diff" else "",
        "yorum": interpret(state, run, row, ours) if kind == "diff" else "",
    }
    tpl_map = DEFAULT_TEMPLATES_EN if lang == "en" else box["templates"]
    template = tpl_map[kind]
    return kind, clean_line(render(template["subject"], values)), render(template["body"], values)


def history(item: dict[str, Any], event: str, details: str = "", actor: str = "kullanici", role: str = "") -> None:
    item["history"].append({"at": now(), "actor": actor, "role": role, "event": event, "details": details})


def _source_digests_for_run(state: dict[str, Any], run: dict[str, Any]) -> dict[str, str]:
    out = {}
    for role in ("a", "b"):
        sid = run.get(role)
        if sid and sid in state.get("sources", {}):
            out[role] = state["sources"][sid]["digest"]
    return out


def prepare(state: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    run = run_of(state, body["run"])
    box = mail(state)
    actor = str(body.get("actor") or "kullanici").strip()
    role = str(body.get("role") or "hazirlayan").strip()
    only = set(body.get("ids") or [])
    counts: dict[str, Any] = {"drafts": 0, "blocked": 0, "kept": 0, "skipped": []}
    draft_ids = []
    src_digests = _source_digests_for_run(state, run)

    for row in run["results"]:
        if only and row["id"] not in only:
            continue
        if row["result"] not in KINDS:
            if row["result"] != SINGLE:
                counts["skipped"].append({
                    "title": row["title"],
                    "result": row["result"],
                    "reason": "Kesin bir fark veya mutabakat sonucu yok; e-posta üretilmez.",
                })
            continue
        identifier = key([run["id"], row["id"]])
        item = box["outbox"].get(identifier)
        if item and item["status"] in ("Gönderiliyor", "Gönderildi"):
            counts["kept"] += 1
            continue
        contact = _find_contact(box, run["spec"]["company"], row)
        lang = (contact or {}).get("language", "tr")
        tok = make_reply_token(state, identifier)
        kind, subject, text = compose(state, run, row, box, lang=lang, reply_token=tok)
        reason, recipients = "", []
        tracking = state["follow"].get(row["id"], {})
        approved_list = _approved_emails(contact)
        if kind == "diff" and tracking.get("status") == "Açıklandı veya kapatıldı":
            reason = "Bulgu kapatılmış; yeni e-posta üretilmedi."
        elif not approved_list:
            reason = "Bu cari için onaylı e-posta adresi tanımlı değil."
        else:
            recipients = approved_list

        due_iso = (date.today() + timedelta(days=int(box["settings"]["reply_days"]))).isoformat()
        if not item:
            item = {
                "id": identifier,
                "run": run["id"],
                "row": row["id"],
                "token": row["token"],
                "title": row["title"],
                "created": now(),
                "edited": False,
                "reply": "",
                "reply_note": "",
                "replied_at": "",
                "suggested_reply": None,
                "sent_at": "",
                "due_date": due_iso,
                "message_id": "",
                "reply_token": tok,
                "prepared_by": actor,
                "approved_by": "",
                "sent_by": "",
                "source_digests": src_digests,
                "history": [],
            }
            box["outbox"][identifier] = item
            history(item, "Oluşturuldu", f"dil={lang}", actor=actor, role=role)
        if not item["edited"] or reason:
            item.update(subject=subject, body=text)
        item["body_sha256"] = hashlib.sha256(item["body"].encode("utf-8")).hexdigest()
        item.update(
            kind=kind,
            language=lang,
            result=row["result"],
            currency=row["currency"],
            period=row["period"],
            company=run["spec"]["company"],
            to=recipients,
            reason=reason,
            due_date=due_iso,
            reply_token=tok,
            source_digests=src_digests,
            status="Engellendi" if reason else "Taslak",
        )
        counts["blocked" if reason else "drafts"] += 1
        if not reason:
            draft_ids.append(identifier)
            log_audit_event(
                state, f"{actor}({role})", "mail", identifier, "taslak_hazırlandı",
                version=run["id"][:8], detail=f"body_sha256={item['body_sha256'][:16]}",
            )
    return {**counts, "draft_ids": draft_ids, "auto": box["settings"]["mode"] == "auto" and box["settings"]["auto_ack"]}


def preview(state: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    """Generate ready-to-edit reconciliation email preview and wizard context."""
    run = run_of(state, body["run"])
    row = next((r for r in run["results"] if r["id"] == body["id"]), None)
    if not row or row["result"] not in KINDS:
        raise ValueError("Bu sonuç için e-posta metni üretilmez.")
    box = mail(state)
    settings = box["settings"]
    contact = _find_contact(box, run["spec"]["company"], row)
    lang = (contact or {}).get("language", "tr")
    kind, subject, text = compose(state, run, row, box, lang=lang)
    ours_k, theirs_k = ("a", "b") if settings["a_side"] == "ours" else ("b", "a")
    ours_val = row.get(ours_k)
    theirs_val = row.get(theirs_k)
    delta_val = (ours_val or 0) - (theirs_val or 0)
    attachments = (
        ["mutabakat-fark-ekstresi.xlsx", "mutabakat-fark-ekstresi.pdf"]
        if kind == "diff" and settings.get("attach_diff_files", True)
        else []
    )
    smtp_missing = []
    if not settings.get("host"):
        smtp_missing.append("SMTP sunucusu")
    if not settings.get("from_email"):
        smtp_missing.append("Gönderen e-posta adresi")
    if settings.get("user") and not password():
        smtp_missing.append("SMTP şifresi")

    contacts_list = []
    if contact:
        if contact.get("contacts_list"):
            contacts_list = list(contact["contacts_list"])
        else:
            contacts_list = [{"person": "", "role": "", "email": e, "approved": True} for e in contact.get("emails") or []]

    identifier = key([run["id"], row["id"]])
    existing = box["outbox"].get(identifier)
    existing_draft = None
    if existing and existing.get("status") in ("Taslak", "Hata", "Engellendi"):
        existing_draft = {
            "id": existing["id"],
            "status": existing["status"],
            "subject": existing.get("subject", subject),
            "body": existing.get("body", text),
            "to": existing.get("to") or [],
            "edited": bool(existing.get("edited")),
            "prepared_by": existing.get("prepared_by", ""),
            "approved_by": existing.get("approved_by", ""),
        }

    return {
        "kind": kind,
        "subject": subject,
        "body": text,
        "to": _approved_emails(contact),
        "contacts": contacts_list,
        "company": run["spec"]["company"],
        "title": row["title"],
        "token": row["token"],
        "period": row["period"],
        "currency": row["currency"],
        "result": row["result"],
        "ours": ours_val,
        "theirs": theirs_val,
        "delta": delta_val,
        "attachments": attachments,
        "test_mode": bool(settings.get("test_mode", True)),
        "test_to": settings.get("test_to", ""),
        "require_approver": bool(settings.get("require_approver", False)),
        "smtp_ready": len(smtp_missing) == 0,
        "smtp_missing": smtp_missing,
        "existing_draft": existing_draft,
    }


def check_ready(settings: dict[str, Any]) -> None:
    if not settings["host"] or not settings["from_email"]:
        raise ValueError("Önce gönderim ayarlarında SMTP sunucusunu ve gönderen adresini girin.")
    if settings["test_mode"] and not settings["test_to"]:
        raise ValueError("Test modu açıkken test alıcısı gerekir. Gerçek alıcılara göndermek için test modunu kapatın.")
    if settings["user"] and not password():
        raise ValueError("SMTP şifresi yok. Ayarlarda girin (yalnız bu oturumda tutulur) veya " + ENV + " ortam değişkenini tanımlayın.")


def outgoing(state: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    box = mail(state)
    settings = dict(box["settings"])
    check_ready(settings)
    actor = str(body.get("actor") or "kullanici").strip()
    role = str(body.get("role") or "").strip()
    wanted = body.get("ids")
    picked = [i for i in box["outbox"].values() if i["status"] == "Taslak" and (wanted is None or i["id"] in wanted)]
    if settings.get("require_approver"):
        unapproved = [i["title"] for i in picked if not i.get("approved_by")]
        if unapproved:
            raise ValueError(f"Çift göz onayı açık: {', '.join(unapproved[:3])} taslağı henüz 'onaylayan' rolüyle onaylanmadı.")
    picked = picked[: int(settings["max_per_send"])]
    plan = []
    ours, theirs = ("a", "b") if settings["a_side"] == "ours" else ("b", "a")
    for item in picked:
        item["status"] = "Gönderiliyor"
        item["sent_by"] = actor
        history(item, "Gönderim başlatıldı", actor=actor, role=role)
        recipients = [settings["test_to"]] if settings["test_mode"] else item["to"]
        subject = ("[TEST] " if settings["test_mode"] else "") + item["subject"]
        attachments = []
        if settings.get("attach_diff_files", True) and item["kind"] == "diff":
            run = state["runs"].get(item["run"])
            row = next((r for r in (run["results"] if run else []) if r["id"] == item["row"]), None)
            if run and row:
                drows = _diff_doc_rows(state, run, row, ours, theirs)
                attachments.append((
                    "mutabakat-fark-ekstresi.xlsx",
                    "application",
                    "vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    build_diff_xlsx_bytes(item["company"], row, drows),
                ))
                attachments.append((
                    "mutabakat-fark-ekstresi.pdf",
                    "application",
                    "pdf",
                    build_diff_pdf_bytes(item["company"], row, drows),
                ))
        plan.append({
            "id": item["id"],
            "to": recipients,
            "subject": subject,
            "body": item["body"],
            "body_sha256": item.get("body_sha256", ""),
            "kind": item["kind"],
            "attachments": attachments,
        })
    return {"settings": settings, "password": password(), "items": plan, "actor": actor, "role": role}


def build_message(settings: dict[str, Any], item: dict[str, Any]) -> EmailMessage:
    message = EmailMessage()
    message["From"] = formataddr((clean_line(settings["from_name"]), settings["from_email"]))
    message["To"] = ", ".join(item["to"])
    if settings["cc"] and not settings["test_mode"]:
        message["Cc"] = settings["cc"]
    if settings["reply_to"]:
        message["Reply-To"] = settings["reply_to"]
    message["Subject"] = clean_line(item["subject"])
    message["Date"] = formatdate(localtime=True)
    domain = settings["from_email"].split("@")[-1] if "@" in settings["from_email"] else "yerel.test"
    message["Message-ID"] = make_msgid(domain=domain)
    message.set_content(item["body"])
    for fname, maintype, subtype, payload in item.get("attachments") or []:
        message.add_attachment(payload, maintype=maintype, subtype=subtype, filename=fname)
    return message


def short(error: Any) -> str:
    return clean_line(error)[:300]


def deliver(settings: dict[str, Any], secret: str, messages: list[EmailMessage]) -> list[tuple[bool, str]]:
    context = ssl.create_default_context()
    try:
        if settings["security"] == "ssl":
            server = smtplib.SMTP_SSL(settings["host"], int(settings["port"]), timeout=20, context=context)
        else:
            server = smtplib.SMTP(settings["host"], int(settings["port"]), timeout=20)
            if settings["security"] == "starttls":
                server.starttls(context=context)
        if settings["user"]:
            server.login(settings["user"], secret)
    except (OSError, smtplib.SMTPException) as error:
        return [(False, "Sunucuya bağlanılamadı: " + short(error))] * len(messages)
    results = []
    with server:
        for message in messages:
            try:
                server.send_message(message)
                results.append((True, ""))
            except (OSError, smtplib.SMTPException) as error:
                results.append((False, short(error)))
    return results


def record(
    state: dict[str, Any],
    items: list[dict[str, Any]],
    outcome: list[tuple[bool, str]],
    messages: list[EmailMessage],
    test: bool,
    actor: str = "kullanici",
    role: str = "",
) -> dict[str, Any]:
    box = mail(state)
    sent = failed = 0
    for item, (ok, error), message in zip(items, outcome, messages):
        entry = box["outbox"].get(item["id"])
        if not entry:
            continue
        if ok and test:
            entry.update(status="Taslak", reason="", test_sent_at=now())
            history(entry, "Test alıcısına gönderildi", ", ".join(item["to"]), actor=actor, role=role)
            sent += 1
        elif ok:
            entry.update(status="Gönderildi", sent_at=now(), message_id=message["Message-ID"], reply="Yanıt bekleniyor", reason="")
            history(entry, "Gönderildi", ", ".join(item["to"]), actor=actor, role=role)
            sent += 1
            log_audit_event(
                state,
                f"{actor}({role})" if role else actor,
                "mail",
                entry["id"],
                "gönderildi",
                version=entry["run"][:8],
                detail=f"to={','.join(item['to'])} body_sha256={entry.get('body_sha256', '')} sources={json.dumps(entry.get('source_digests', {}))}",
            )
            current = state["follow"].get(entry["row"], {})
            if entry["kind"] == "diff" and current.get("status", "İncelenecek") == "İncelenecek":
                follow(state, {
                    "run": entry["run"],
                    "id": entry["row"],
                    "status": "Açıklama veya belge bekleniyor",
                    "note": current.get("note") or "Mutabakat e-postası gönderildi; karşı taraf yanıtı bekleniyor.",
                    "reason": current.get("reason", ""),
                    "owner": current.get("owner", ""),
                    "corrected": current.get("corrected", False),
                    "candidate": current.get("candidate", ""),
                    "actor": actor,
                })
        else:
            entry.update(status="Hata", reason=error)
            history(entry, "Gönderilemedi", error, actor=actor, role=role)
            failed += 1
    return {"sent": sent, "failed": failed, "test": test}


def send_flow(db: Any, transaction: Any, body: dict[str, Any]) -> dict[str, Any]:
    plan = transaction(db, lambda s: outgoing(s, body), True)
    if not plan["items"]:
        return {"sent": 0, "failed": 0, "test": plan["settings"]["test_mode"]}
    messages = [build_message(plan["settings"], i) for i in plan["items"]]
    try:
        outcome = deliver(plan["settings"], plan["password"], messages)
    except Exception as error:
        outcome = [(False, "Beklenmeyen hata: " + short(error))] * len(messages)
    return transaction(
        db,
        lambda s: record(s, plan["items"], outcome, messages, plan["settings"]["test_mode"], plan["actor"], plan["role"]),
        True,
    )


def test_flow(db: Any, transaction: Any) -> dict[str, Any]:
    settings = transaction(db, lambda s: dict(mail(s)["settings"]))
    check_ready(settings)
    if not settings["test_to"]:
        raise ValueError("Test alıcısı girin.")
    item = {
        "to": [settings["test_to"]],
        "subject": "Mutabakat e-posta bağlantı testi",
        "body": "Bu ileti Muhasebe Çalışma Alanı SMTP ayarlarını denemek için gönderildi.",
        "attachments": [],
    }
    ok, error = deliver(settings, password(), [build_message(settings, item)])[0]
    if not ok:
        raise ValueError(error)
    return {"ok": True}


def _classify_reply_text(text: str) -> str:
    low = norm(text)
    dispute_kw = ("itiraz", "mutabık değil", "mutabik degil", "uyuşmuyor", "fark", "eksik", "hatalı", "disagree", "discrepancy")
    agree_kw = ("mutabıkız", "mutabikiz", "mutabıkım", "uyumludur", "onaylıyoruz", "agreed", "confirm")
    if any(k in low for k in dispute_kw):
        return "Karşı taraf itiraz etti"
    if any(k in low for k in agree_kw):
        return "Karşı taraf mutabık"
    return "Belirsiz — inceleme gerekli"


def ingest_raw_replies(state: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    """Match inbound RFC822 emails by In-Reply-To / References; store classification as SUGGESTION ONLY."""
    box = mail(state)
    by_msgid = {i["message_id"]: i for i in box["outbox"].values() if i.get("message_id")}
    matched = 0
    for b64_msg in body.get("raw_messages") or []:
        raw = base64.b64decode(b64_msg)
        msg = email.message_from_bytes(raw, policy=policy.default)
        refs = f"{msg.get('In-Reply-To', '')} {msg.get('References', '')}"
        hit = next((item for mid, item in by_msgid.items() if mid and mid in refs), None)
        if not hit:
            continue
        plain_part = msg.get_body(preferencelist=("plain",)) if msg.is_multipart() else msg
        content = plain_part.get_content() if plain_part else ""
        classification = _classify_reply_text(str(content))
        hit["suggested_reply"] = {
            "at": now(),
            "from": str(msg.get("From", "")),
            "subject": str(msg.get("Subject", "")),
            "snippet": clean_line(content)[:400],
            "classification": classification,
            "approved": False,
        }
        history(hit, "Gelen yanıt eşleşti (öneri)", f"{classification}: {clean_line(content)[:120]}", actor="imap")
        matched += 1
    return {"matched": matched}


def poll_imap(db: Any, transaction: Any) -> dict[str, Any]:
    """Fetch unseen replies over IMAP outside the SQLite write lock, then match via ingest_raw_replies."""
    settings = transaction(db, lambda s: dict(mail(s)["settings"]))
    if not settings.get("imap_host") or not settings.get("imap_user"):
        raise ValueError("IMAP sunucusu ve kullanıcı adı ayarlanmadı.")
    secret = imap_password()
    if not secret:
        raise ValueError(f"IMAP şifresi yok ({IMAP_ENV} veya ayarlar).")
    conn = (
        imaplib.IMAP4_SSL(settings["imap_host"], int(settings.get("imap_port", 993)))
        if settings.get("imap_ssl", True)
        else imaplib.IMAP4(settings["imap_host"], int(settings.get("imap_port", 143)))
    )
    raw_b64_list: list[str] = []
    try:
        conn.login(settings["imap_user"], secret)
        conn.select("INBOX")
        typ, data = conn.search(None, "UNSEEN")
        if typ == "OK" and data and data[0]:
            for num in data[0].split()[:50]:
                ftyp, fdata = conn.fetch(num, "(RFC822)")
                if ftyp == "OK" and fdata and isinstance(fdata[0], tuple):
                    raw_b64_list.append(base64.b64encode(fdata[0][1]).decode("ascii"))
    finally:
        try:
            conn.logout()
        except Exception:
            pass
    if not raw_b64_list:
        return {"fetched": 0, "matched": 0}
    res = transaction(db, lambda s: ingest_raw_replies(s, {"raw_messages": raw_b64_list}), True)
    return {"fetched": len(raw_b64_list), "matched": res["matched"]}


def public_reply(state: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    """Handle one-click signed counterparty reply link (disabled locally unless hosted_reply_enabled=True)."""
    box = mail(state)
    if not box["settings"].get("hosted_reply_enabled"):
        raise PermissionError("İmzalı web yanıt bağlantısı yerel sürümde kapalıdır (barındırılan sürüm gerektirir).")
    item_id = verify_reply_token(state, str(body.get("token") or ""))
    item = box["outbox"].get(item_id)
    if not item or item["status"] != "Gönderildi":
        raise ValueError("Yanıtlanacak gönderilmiş mutabakat kaydı bulunamadı.")
    decision = str(body.get("decision") or "").strip().lower()
    if decision not in ("mutabik", "itiraz"):
        raise ValueError("Yanıt 'mutabik' veya 'itiraz' olmalıdır.")
    mapped = "Karşı taraf mutabık" if decision == "mutabik" else "Karşı taraf itiraz etti"
    note = str(body.get("note") or "").strip()[:1000]
    item["reply"] = mapped
    item["reply_note"] = note
    item["replied_at"] = now()
    history(item, f"İmzalı bağlantıyla yanıt: {mapped}", note, actor="karsi_taraf")
    log_audit_event(state, "karsi_taraf", "mail", item_id, f"imzali_yanit:{decision}", detail=note)
    return {"ok": True, "reply": mapped, "auto_closed": False}


def prepare_reminders(state: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    """Identify sent items past due_date without reply, build assignee task list, and create reminder drafts."""
    box = mail(state)
    ref_date = str(body.get("as_of") or date.today().isoformat())[:10]
    overdue_tasks = []
    reminder_drafts = 0
    for item in list(box["outbox"].values()):
        if item["status"] != "Gönderildi" or item.get("reply") != "Yanıt bekleniyor":
            continue
        due = str(item.get("due_date") or "")[:10]
        if not due or ref_date <= due:
            continue
        trk = state["follow"].get(item["row"], {})
        overdue_tasks.append({
            "mail_id": item["id"],
            "title": item["title"],
            "company": item["company"],
            "due_date": due,
            "owner": trk.get("owner") or "Atanmamış",
            "to": item["to"],
        })
        rem_id = key(["reminder", item["id"], due])
        if rem_id not in box["outbox"]:
            rem_entry = {
                **item,
                "id": rem_id,
                "kind": item["kind"],
                "is_reminder": True,
                "parent_mail_id": item["id"],
                "subject": clean_line("[HATIRLATMA] " + item["subject"]),
                "body": "Hatırlatma notu: Önceki mutabakat e-postamıza henüz yanıt ulaşmamıştır.\n\n" + item["body"],
                "status": "Taslak",
                "created": now(),
                "sent_at": "",
                "message_id": "",
                "approved_by": "",
                "history": [],
            }
            rem_entry["body_sha256"] = hashlib.sha256(rem_entry["body"].encode("utf-8")).hexdigest()
            history(rem_entry, "Hatırlatma taslağı oluşturuldu", f"as_of={ref_date}")
            box["outbox"][rem_id] = rem_entry
            reminder_drafts += 1
    return {"as_of": ref_date, "overdue_count": len(overdue_tasks), "reminder_drafts": reminder_drafts, "tasks": overdue_tasks}


def weekly_pilot_metrics(state: dict[str, Any]) -> dict[str, Any]:
    """Compute pilot decision metrics strictly from real timestamps and state records (zero fabricated scores)."""
    box = mail(state)
    sent_items = [i for i in box["outbox"].values() if i.get("sent_at")]
    replied_items = [
        i for i in sent_items
        if i.get("reply") in ("Karşı taraf mutabık", "Karşı taraf itiraz etti")
    ]
    durations_hours = []
    for i in replied_items:
        if i.get("replied_at") and i.get("sent_at"):
            try:
                t0 = datetime.fromisoformat(i["sent_at"].replace("Z", "+00:00"))
                t1 = datetime.fromisoformat(i["replied_at"].replace("Z", "+00:00"))
                durations_hours.append(max(0.0, (t1 - t0).total_seconds() / 3600.0))
            except ValueError:
                pass
    verified_closed = sum(
        1 for trk in (state.get("follow") or {}).values()
        if str(trk.get("verification", "")).startswith("Sonraki veride farkın kapandığı")
    )
    rejected_aliases = sum(1 for a in (state.get("aliases") or []) if not a.get("active", True))
    fv = (state.get("metrics") or {}).get("first_value") or []
    avg_run_sec = round(sum(x.get("elapsed_seconds", 0) for x in fv) / len(fv), 2) if fv else 0.0

    rate = round((len(replied_items) / len(sent_items)) * 100.0, 1) if sent_items else 0.0
    avg_resp_h = round(sum(durations_hours) / len(durations_hours), 2) if durations_hours else 0.0
    return {
        "generated_at": now(),
        "emails_sent": len(sent_items),
        "emails_replied": len(replied_items),
        "response_rate_pct": rate,
        "avg_response_hours": avg_resp_h,
        "verified_closed_diffs": verified_closed,
        "rejected_alias_count": rejected_aliases,
        "avg_reconcile_seconds": avg_run_sec,
        "note": "Tüm metrikler gerçek işlem ve zaman damgalarından hesaplanmıştır; yapay puan içermez.",
    }


def migrate_mail_to_sqlite_tables(db_path: Path, state: dict[str, Any]) -> dict[str, Any]:
    """Migrate JSON mail contacts, outbox, and events into normalized SQLite tables."""
    box = mail(state)
    with closing(sqlite3.connect(str(db_path))) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS mail_contacts (
                contact_key TEXT PRIMARY KEY,
                company TEXT NOT NULL,
                name TEXT NOT NULL,
                tax_id TEXT NOT NULL DEFAULT '',
                account TEXT NOT NULL DEFAULT '',
                language TEXT NOT NULL DEFAULT 'tr',
                emails_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS mail_outbox (
                id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL,
                row_id TEXT NOT NULL,
                company TEXT NOT NULL,
                title TEXT NOT NULL,
                kind TEXT NOT NULL,
                status TEXT NOT NULL,
                recipients_json TEXT NOT NULL,
                subject TEXT NOT NULL,
                body TEXT NOT NULL,
                body_sha256 TEXT NOT NULL DEFAULT '',
                message_id TEXT NOT NULL DEFAULT '',
                reply TEXT NOT NULL DEFAULT '',
                sent_at TEXT NOT NULL DEFAULT '',
                due_date TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS mail_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                mail_id TEXT NOT NULL,
                at TEXT NOT NULL,
                actor TEXT NOT NULL,
                role TEXT NOT NULL,
                event TEXT NOT NULL,
                details TEXT NOT NULL
            );
            """
        )
        c_count = o_count = e_count = 0
        for ckey, c in box["contacts"].items():
            conn.execute(
                """INSERT OR REPLACE INTO mail_contacts
                   (contact_key, company, name, tax_id, account, language, emails_json, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    ckey,
                    c.get("company", ""),
                    c.get("name", ""),
                    c.get("tax_id", ""),
                    c.get("account", ""),
                    c.get("language", "tr"),
                    json.dumps(_approved_emails(c), ensure_ascii=False),
                    c.get("updated_at") or now(),
                ),
            )
            c_count += 1
        conn.execute("DELETE FROM mail_events")
        for oid, item in box["outbox"].items():
            conn.execute(
                """INSERT OR REPLACE INTO mail_outbox
                   (id, run_id, row_id, company, title, kind, status, recipients_json, subject, body, body_sha256, message_id, reply, sent_at, due_date)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    oid,
                    item.get("run", ""),
                    item.get("row", ""),
                    item.get("company", ""),
                    item.get("title", ""),
                    item.get("kind", ""),
                    item.get("status", ""),
                    json.dumps(item.get("to") or [], ensure_ascii=False),
                    item.get("subject", ""),
                    item.get("body", ""),
                    item.get("body_sha256", ""),
                    item.get("message_id", ""),
                    item.get("reply", ""),
                    item.get("sent_at", ""),
                    item.get("due_date", ""),
                ),
            )
            o_count += 1
            for h in item.get("history") or []:
                conn.execute(
                    "INSERT INTO mail_events (mail_id, at, actor, role, event, details) VALUES (?, ?, ?, ?, ?, ?)",
                    (oid, h.get("at", ""), h.get("actor", "kullanici"), h.get("role", ""), h.get("event", ""), h.get("details", "")),
                )
                e_count += 1
        conn.commit()
    return {"contacts_migrated": c_count, "outbox_migrated": o_count, "events_migrated": e_count}


def kvkk_erase_contact(state: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    """Erase personal email contact data upon request or retention expiry and record KVKK access/erasure log."""
    box = mail(state)
    actor = str(body.get("actor") or "kullanici").strip()
    ckey = body.get("key") or contact_key(body.get("company", ""), body.get("name", ""))
    removed = box["contacts"].pop(ckey, None)
    # Also redact recipient PII in unsent drafts for that contact
    for item in box["outbox"].values():
        if item["status"] in ("Taslak", "Engellendi") and contact_key(item.get("company", ""), item.get("token", item["title"])) == ckey:
            item["to"] = []
    box["pii_access_log"].append({
        "at": now(),
        "actor": actor,
        "action": "kvkk_silme",
        "target_key": ckey,
        "found": bool(removed),
    })
    log_audit_event(state, actor, "kvkk", ckey, "kisisel_veri_silindi", detail="Rehber kaydı KVKK kapsamında silindi.")
    return {"erased": bool(removed), "key": ckey}


def save_settings(state: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    box = mail(state)
    current = dict(box["settings"])
    text = lambda k: str(body.get(k, current[k]) or "").strip()
    new = {
        **current,
        "host": text("host"),
        "user": text("user"),
        "from_name": clean_line(text("from_name")),
        "signature": str(body.get("signature", current["signature"]) or "").strip(),
        "hosted_base_url": text("hosted_base_url"),
        "imap_host": text("imap_host"),
        "imap_user": text("imap_user"),
    }
    for field in ("from_email", "reply_to", "test_to"):
        value = text(field)
        if value and not EMAIL.match(value):
            raise ValueError("Geçerli bir e-posta adresi girin: " + field)
        new[field] = value
    new["cc"] = ", ".join(emails(body.get("cc", current["cc"]), 3))
    try:
        new["port"] = int(body.get("port", current["port"]))
        new["reply_days"] = int(body.get("reply_days", current["reply_days"]))
        new["max_per_send"] = int(body.get("max_per_send", current["max_per_send"]))
        new["imap_port"] = int(body.get("imap_port", current.get("imap_port", 993)))
        new["retention_days"] = int(body.get("retention_days", current.get("retention_days", 365)))
    except (TypeError, ValueError) as error:
        raise ValueError("Port, yanıt süresi, saklama süresi ve gönderim sınırı sayı olmalı.") from error
    if not 1 <= new["port"] <= 65535 or not 1 <= new["reply_days"] <= 60 or not 1 <= new["max_per_send"] <= 500 or not 1 <= new["retention_days"] <= 3650:
        raise ValueError("Port 1–65535, yanıt süresi 1–60 gün, gönderim sınırı 1–500, saklama süresi 1–3650 gün olmalı.")
    new["security"] = body.get("security", current["security"])
    new["a_side"] = body.get("a_side", current["a_side"])
    new["mode"] = body.get("mode", current["mode"])
    if new["security"] not in ("starttls", "ssl", "none") or new["a_side"] not in ("ours", "theirs") or new["mode"] not in ("review", "auto"):
        raise ValueError("Güvenlik, kaynak tarafı ve gönderim modu seçimlerini kontrol edin.")
    new["test_mode"] = bool(body.get("test_mode", current["test_mode"]))
    new["auto_ack"] = bool(body.get("auto_ack", current["auto_ack"]))
    new["attach_diff_files"] = bool(body.get("attach_diff_files", current.get("attach_diff_files", True)))
    new["require_approver"] = bool(body.get("require_approver", current.get("require_approver", False)))
    new["hosted_reply_enabled"] = bool(body.get("hosted_reply_enabled", current.get("hosted_reply_enabled", False)))
    new["imap_ssl"] = bool(body.get("imap_ssl", current.get("imap_ssl", True)))
    if new["mode"] == "auto" and not new["auto_ack"]:
        raise ValueError("Onaysız otomatik gönderim için sorumluluk kutusunu işaretleyin.")
    if not new["test_mode"] and not (new["host"] and new["from_email"]):
        raise ValueError("Test modunu kapatmadan önce SMTP sunucusunu ve gönderen adresini girin.")
    if body.get("password"):
        _secret["password"] = str(body["password"])
    if body.get("imap_password"):
        _secret["imap_password"] = str(body["imap_password"])
    box["settings"] = new
    return view(state)["settings"]


def save_templates(state: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    box = mail(state)
    if body.get("reset"):
        box["templates"] = {k: dict(v) for k, v in DEFAULT_TEMPLATES.items()}
        return box["templates"]
    for kind in ("match", "diff"):
        subject, text = str(body.get(kind + "_subject", "")).strip(), str(body.get(kind + "_body", "")).strip()
        if not subject or not text or len(text) > 6000 or len(subject) > 300:
            raise ValueError("Konu ve metin boş olamaz; metin en fazla 6000 karakter olmalı.")
        unknown = set(re.findall(r"\{\{(\w+)\}\}", subject + text)) - set(PLACEHOLDERS)
        if unknown:
            raise ValueError("Tanımsız alan: " + ", ".join(sorted(unknown)))
        box["templates"][kind] = {"subject": subject, "body": text}
    return box["templates"]


def save_contact(state: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    box = mail(state)
    actor = str(body.get("actor") or "kullanici").strip()
    company = str(body.get("company", "")).strip()
    if body.get("delete"):
        box["contacts"].pop(body["delete"], None)
        box["pii_access_log"].append({"at": now(), "actor": actor, "action": "rehber_silme", "target_key": body["delete"]})
        return {"deleted": True}
    if body.get("bulk") is not None:
        saved, errors = 0, []
        for number, line in enumerate(str(body["bulk"]).splitlines(), 1):
            if not line.strip():
                continue
            name, _, addresses = line.partition(";")
            try:
                found = emails(addresses)
                if not name.strip() or not found:
                    raise ValueError("Unvan/anahtar ve en az bir e-posta adresi gerekir.")
                ckey = contact_key(company, name)
                box["contacts"][ckey] = {
                    "name": name.strip(),
                    "company": company,
                    "tax_id": "",
                    "account": "",
                    "language": "tr",
                    "emails": found,
                    "contacts_list": [{"person": "", "email": e, "approved": True} for e in found],
                    "updated_at": now(),
                }
                saved += 1
            except ValueError as error:
                errors.append(f"{number}. satır: {error}")
        box["pii_access_log"].append({"at": now(), "actor": actor, "action": "toplu_rehber_ekleme", "count": saved})
        return {"saved": saved, "errors": errors}

    name = str(body.get("name", "")).strip()
    tax_id = str(body.get("tax_id", "")).strip()
    account = str(body.get("account", "")).strip()
    lang = str(body.get("language") or "tr").strip().lower()
    if lang not in ("tr", "en"):
        raise ValueError("Dil 'tr' veya 'en' olmalı.")
    if not name and (tax_id or account):
        name = " / ".join(x for x in (tax_id, account) if x)
    if not name or not company:
        raise ValueError("Şirket ve cari anahtarı/unvanı girin.")

    contacts_list = body.get("contacts_list")
    if contacts_list is not None:
        validated_list = []
        for c in contacts_list:
            addr = str(c.get("email") or "").strip()
            if not EMAIL.match(addr):
                raise ValueError(f"Geçersiz e-posta adresi: {addr}")
            validated_list.append({
                "person": str(c.get("person") or "").strip(),
                "role": str(c.get("role") or "").strip(),
                "email": addr,
                "approved": bool(c.get("approved", True)),
            })
        if not validated_list:
            raise ValueError("En az bir yetkili e-posta adresi girin.")
        approved = [c["email"] for c in validated_list if c["approved"]]
    else:
        addresses = emails(body.get("emails"))
        if not addresses:
            raise ValueError("En az bir e-posta adresi girin.")
        validated_list = [{"person": "", "role": "", "email": e, "approved": True} for e in addresses]
        approved = addresses

    ckey = contact_key(company, name)
    existing = box["contacts"].get(ckey) if body.get("append") else None
    if existing:
        existing_list = list(existing.get("contacts_list") or [{"person": "", "role": "", "email": e, "approved": True} for e in existing.get("emails") or []])
        seen = {c["email"].lower() for c in existing_list}
        for c in validated_list:
            if c["email"].lower() not in seen:
                existing_list.append(c)
                seen.add(c["email"].lower())
        validated_list = existing_list
        approved = [c["email"] for c in validated_list if c.get("approved", True)]
        tax_id = tax_id or existing.get("tax_id", "")
        account = account or existing.get("account", "")
        lang = body.get("language") and lang or existing.get("language", "tr")

    box["contacts"][ckey] = {
        "name": name,
        "company": company,
        "tax_id": tax_id,
        "account": account,
        "language": lang,
        "emails": approved,
        "contacts_list": validated_list,
        "updated_at": now(),
    }
    box["pii_access_log"].append({"at": now(), "actor": actor, "action": "rehber_kayit", "target_key": ckey})
    return {"saved": 1, "errors": []}


def item_action(state: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    box = mail(state)
    item = box["outbox"].get(body.get("id"))
    if not item:
        raise ValueError("E-posta kaydı bulunamadı.")
    action = body.get("action")
    actor = str(body.get("actor") or "kullanici").strip()
    role = str(body.get("role") or "").strip()

    if action == "edit":
        if item["status"] not in ("Taslak", "Hata", "Engellendi"):
            raise ValueError("Yalnızca gönderilmemiş taslaklar düzenlenir.")
        subject, text = clean_line(body.get("subject", "")), str(body.get("body", "")).strip()
        if not subject or not text:
            raise ValueError("Konu ve metin boş olamaz.")
        chosen_to = body.get("to")
        if chosen_to is not None:
            if isinstance(chosen_to, str):
                chosen_to = emails(chosen_to)
            else:
                chosen_to = [str(e).strip() for e in chosen_to if str(e).strip()]
            run = state.get("runs", {}).get(item["run"])
            row = next((r for r in (run["results"] if run else []) if r["id"] == item["row"]), None)
            contact = _find_contact(box, item.get("company", ""), row or {"token": item.get("token", ""), "title": item.get("title", "")})
            approved_set = {e.lower() for e in _approved_emails(contact)}
            if not chosen_to:
                raise ValueError("En az bir onaylı alıcı seçmelisiniz.")
            unapproved = [e for e in chosen_to if e.lower() not in approved_set]
            if unapproved:
                raise ValueError("Yalnızca onaylı rehber adresleri seçilebilir: " + ", ".join(unapproved))
            item["to"] = chosen_to
        body_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
        new_status = "Taslak" if item.get("to") else "Engellendi"
        item.update(
            subject=subject,
            body=text,
            body_sha256=body_hash,
            edited=True,
            status=new_status,
            reason="" if new_status == "Taslak" else item.get("reason", ""),
            approved_by="",
        )
        history(item, "Elle düzenlendi", actor=actor, role=role)
    elif action == "approve":
        if item["status"] != "Taslak":
            raise ValueError("Yalnızca taslak durumundaki e-postalar onaylanabilir.")
        if role != "onaylayan":
            raise ValueError("Taslak onayı için 'onaylayan' rolü gerekir.")
        if item.get("prepared_by") and item["prepared_by"] == actor:
            raise ValueError("Taslağı hazırlayan kişi kendi taslağını onaylayamaz (çift göz kuralı).")
        item["approved_by"] = actor
        history(item, "Onaylandı", f"body_sha256={item.get('body_sha256', '')[:16]}", actor=actor, role=role)
        log_audit_event(state, f"{actor}({role})", "mail", item["id"], "onaylandı", detail=f"body_sha256={item.get('body_sha256', '')}")
    elif action == "reply":
        if item["status"] != "Gönderildi" or body.get("reply") not in REPLIES:
            raise ValueError("Yanıt durumu yalnızca gönderilmiş e-postalar için seçilir.")
        item["reply"] = body["reply"]
        item["reply_note"] = str(body.get("note", "")).strip()[:1000]
        item["replied_at"] = now()
        history(item, "Yanıt durumu: " + item["reply"], item["reply_note"], actor=actor, role=role)
    elif action == "approve-suggestion":
        sugg = item.get("suggested_reply")
        if not sugg or sugg.get("classification") not in REPLIES:
            raise ValueError("Onaylanacak geçerli bir yanıt önerisi yok.")
        item["reply"] = sugg["classification"]
        item["reply_note"] = sugg.get("snippet", "")
        item["replied_at"] = now()
        sugg["approved"] = True
        sugg["approved_by"] = actor
        history(item, "Gelen yanıt önerisi onaylandı: " + item["reply"], item["reply_note"], actor=actor, role=role)
        log_audit_event(state, actor, "mail", item["id"], "yanit_onerisi_onaylandi", detail=item["reply"])
    elif action == "reset":
        if item["status"] != "Gönderiliyor":
            raise ValueError("Yalnızca sonucu belirsiz kalan gönderimler sıfırlanır.")
        item["status"] = "Taslak"
        history(item, "Gönderilmediği doğrulanarak taslağa alındı", actor=actor, role=role)
    elif action == "discard":
        if item["status"] in ("Gönderiliyor", "Gönderildi"):
            raise ValueError("Gönderilmiş veya gönderilen kayıt silinemez.")
        del box["outbox"][item["id"]]
    else:
        raise ValueError("Geçersiz işlem.")
    return {"ok": True}


def view(state: dict[str, Any]) -> dict[str, Any]:
    box = mail(state)
    outbox = sorted(box["outbox"].values(), key=lambda i: i["created"], reverse=True)
    return {
        "settings": box["settings"],
        "password_set": bool(password()),
        "imap_password_set": bool(imap_password()),
        "env": ENV,
        "imap_env": IMAP_ENV,
        "deliverability_notice": DELIVERABILITY_NOTICE,
        "templates": box["templates"],
        "placeholders": PLACEHOLDERS,
        "replies": REPLIES,
        "contacts": list(box["contacts"].items()),
        "outbox": outbox[:500],
        "pii_access_log": box.get("pii_access_log", [])[-50:],
    }
