"""Load a linked, clearly marked pilot into a fresh SQLite workspace."""
import argparse
import base64
from datetime import date, timedelta
from pathlib import Path

from control import compare
from desk_report import report, workbook
from sources import inspect, FIELDS
from storage import transaction
from tracking import save_template
from workspace import (desk, operation, document, missing, routing_rule, routing, adjustment, receipt, presets)
from service import api as service
from report import report as accounting_report, xlsx as accounting_xlsx

ROOT=Path(__file__).resolve().parent
COMPANY="Örnek Şirket"


def file(name):
    return {"name":name,"data":base64.b64encode((ROOT/"examples"/name).read_bytes()).decode()}


def financial_source(state,name):
    body={**file(name),"kind":"movement","measure":"net","date_field":"date","example":True}
    preview=inspect(state,body,"preview")
    mapping={k:preview["header"].index(label) for k,label in FIELDS.items() if label in preview["header"]}
    return inspect(state,{**body,"mapping":mapping},"import")["id"]


def service_source(state,name,kind):
    body={**file(name),"kind":kind,"example":True}
    preview=service.process(state,body,"preview")
    mapping={k:preview["header"].index(k) for k in service.FIELDS[kind] if k in preview["header"]}
    return service.process(state,{**body,"mapping":mapping},"import")


def seed(state):
    if state["sources"] or state["runs"] or any(desk(state).values()) or state.get("service"):
        raise ValueError("Örnek kurulum için boş ve ayrı bir SQLite dosyası seçin.")
    a=financial_source(state,"ORNEK-kaynak-A.csv")
    b=financial_source(state,"ORNEK-kaynak-B.csv")
    scope={"a":a,"b":b,"start":"2026-10-01","end":"2026-10-31","a_start":"2026-10-01","a_end":"2026-10-31",
        "b_start":"2026-10-01","b_end":"2026-10-31","company":COMPANY,"group":"title","bucket":"month","sign":"debit",
        "opening":"exclude","tax_scope":"Örnek ortak kapsam","confirm":True,"tolerance":"0"}
    run=compare(state,scope)
    save_template(state,{"run":run["id"],"name":"Örnek aylık unvan kontrolü"})
    now=date.today()
    op=operation(state,{"company":COMPANY,"title":"Mavi AŞ","kind":"Fiş","number":"ÖRNEK-F-017","date":now.isoformat(),
        "unit":"Muhasebe","source_status":"İşlendi","status":"Belge/bilgi bekliyor","current_owner":"Deniz Örnek",
        "owner":"Selin Örnek","next":"Mahsup belgesini iste","due":(now+timedelta(days=4)).isoformat(),"example":True})
    missing(state,{"operation":op["id"],"kind":"Mahsup belgesi","contact":"Tedarikçi muhasebesi",
        "date":(now-timedelta(days=5)).isoformat(),"due":(now+timedelta(days=4)).isoformat(),"note":"İşlem referansını teyit edin."})
    routing_rule(state,{"company":COMPANY,"unit":"Muhasebe","kind":"Fiş","expected":"Selin Örnek",
        "reason":"Kurgusal pilot kuralı · Muhasebe fişlerini örnek ekip sorumlusu inceler.","confirmed":True})
    routing(state,{})
    document(state,{"file":file("ORNEK-KDV2-Mart.pdf"),"company":COMPANY,"kind":"KDV-2","date":"2026-03-31",
        "title":"Mavi AŞ","number":"ÖRNEK-KDV2-03","note":"Kurgusal arşiv kataloğu kaydı.","example":True})
    d1=document(state,{"file":file("ORNEK-Tutar-Iadesi.pdf"),"company":COMPANY,"kind":"Ödeme belgesi","date":now.isoformat(),
        "title":"Mavi AŞ","number":"ÖRNEK-IADE-001","operation":op["id"],"example":True})
    service_source(state,"ORNEK-kapanislar.csv","closures")
    service_source(state,"ORNEK-ucretler.csv","charges")
    service_source(state,"ORNEK-ucretler-kasim.csv","charges")
    f=next(f for f in service.view(state)["findings"] if f["amount"]==12000)
    claim=adjustment(state,{"operation":op["id"],"service":f["id"],"date":"2026-11-12",
        "currency":"TRY","asked":"120,00","due":(now+timedelta(days=7)).isoformat(),
        "note":"Örnek kapanış sonrası ücret talebi. Vergi dağılımı kaynakla sınırlı.","net":"100,00","vat":"20,00","gross":"120,00"})
    adjustment(state,{"id":claim["id"],"accepted":"100,00","response":"Kurgusal tedarikçi 100,00 TRY kabul etti.",
        "note":claim["note"],"due":claim["due"]})
    receipt(state,{"id":claim["id"],"document":d1["id"],"reference":"ÖRNEK-IADE-001","kind":"Nakit iade",
        "amount":"40,00","date":now.isoformat(),"confirmed":True})
    presets(state,{"name":"Örnek KDV-2 belge envanteri","filters":{"kind":"documents","area":"documents",
        "filters":{"kind":"KDV-2"},"group":"period"}})
    return run["id"]


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--db",type=Path,default=ROOT/"data"/"ornek-calisma.sqlite3")
    parser.add_argument("--exports",type=Path)
    args=parser.parse_args()
    run=transaction(args.db,seed,True)
    print("Kurgusal çalışma alanı hazır:",args.db)
    if args.exports:
        args.exports.mkdir(exist_ok=True,parents=True)
        payloads={
            "ORNEK-Calisma-Alani-Iade-Raporu.xlsx":lambda s:workbook(report(s,{"area":"returns","group":"status"})),
            "ORNEK-Calisma-Alani-Muhasebe-Kontrolu.xlsx":lambda s:accounting_xlsx(accounting_report(s,{"run":run,"pivot":"both"})),
        }
        for name,export in payloads.items():
            (args.exports/name).write_bytes(transaction(args.db,export))

