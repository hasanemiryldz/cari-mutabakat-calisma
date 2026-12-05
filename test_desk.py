"""Acceptance tests for the linked local workspace."""
import base64
from io import BytesIO
import unittest
from zipfile import ZipFile

from openpyxl import load_workbook

from app import ROOT
import test_workflow as shared


class DeskTests(unittest.TestCase):
    setUp=shared.Pilot.setUp
    start=shared.Pilot.start
    stop=staticmethod(shared.Pilot.stop)
    call=shared.Pilot.call
    stage=shared.Pilot.stage
    source=shared.Pilot.source

    @staticmethod
    def data(name):
        return {"name":name,"data":base64.b64encode((ROOT/"examples"/name).read_bytes()).decode()}

    def document(self,name,kind,**fields):
        return self.call("document",{"file":self.data(name),"company":"Örnek Şirket","kind":kind,"date":"2026-03-15",
                                     "title":"Mavi AŞ","example":True,**fields})

    def setup_operation(self):
        return self.call("operation",{"company":"Örnek Şirket","title":"Mavi AŞ","kind":"Fiş","number":"ÖRNEK-F01",
             "date":"2026-03-15","source_status":"İşlendi","status":"Belge/bilgi bekliyor","unit":"Muhasebe",
             "current_owner":"Deniz","due":"2026-03-20","next":"Belgeyi iste","example":True})

    def service(self,name,kind,code=200):
        body={**self.data(name),"kind":kind,"example":True}
        preview=self.call("service-preview",body)
        mapping={f:preview["header"].index(f) for f in self.config["desk"]["service_fields"][kind] if f in preview["header"]}
        payload={**body,"mapping":mapping,"sheet":preview["sheet"]}
        validation=self.call("service-validate",payload)
        self.assertGreater(validation["valid"],0)
        return self.call("service-import",payload,code=code)

    def test_documents_search_missing_and_backup(self):
        op=self.setup_operation()
        vat=self.document("ORNEK-KDV2-Mart.pdf","KDV-2")
        self.call("document",{"file":self.data("ORNEK-KDV2-Mart.pdf"),"company":"Örnek Şirket","kind":"KDV-2",
                              "date":"2026-03-15","example":True},code=400)
        self.assertEqual(self.call("document-file",{"id":vat["id"]},binary=True),(ROOT/"examples"/"ORNEK-KDV2-Mart.pdf").read_bytes())
        preview=self.call("document-page",{"id":vat["id"],"page":1})
        self.assertEqual((preview["page"],preview["pages"]),(1,1))
        self.assertTrue(base64.b64decode(preview["image"]).startswith(b"\x89PNG\r\n\x1a\n"))
        for text in ("KDV 2","Mart KDV-2","KDV2"):
            search=self.call("search",{"query":text})
            self.assertEqual([r["id"] for r in search["rows"]],[vat["id"]])
        self.assertEqual(self.call("search",{"query":"Mart KDV-2","period":"2026-10"})["total"],0)
        self.assertIn("Genel bilgi",self.call("search",{"query":"KDV-2 nedir?"})["scope"])
        req=self.call("missing",{"operation":op["id"],"kind":"Mahsup belgesi","contact":"Tedarikçi",
                                 "date":"2026-03-15","due":"2026-03-20","note":"=1+1"})
        self.assertEqual(self.call("search",{"query":"Eksik belgeler"})["total"],1)
        self.call("missing",{"id":req["id"],"document":vat["id"],"note":"Kontrol"},code=400)
        good=self.document("ORNEK-Mahsup-Belgesi.pdf","Mahsup belgesi")
        self.call("missing",{"id":req["id"],"document":good["id"],"note":"Belge numarası kontrol edildi"})
        record=self.call("desk-detail",{"kind":"operations","id":op["id"]})
        self.assertEqual(record["item"]["source_status"],"İşlendi")
        self.assertEqual(record["item"]["status"],"Belge/bilgi bekliyor")
        self.assertEqual(record["documents"][0]["id"],good["id"])
        self.assertEqual(self.call("search",{"query":"Eksik belgeler"})["total"],0)
        self.assertEqual(self.call("desk-report",{"area":"documents","filters":{"kind":"KDV-2"}})["rows"][0]["id"],vat["id"])
        snapshot=self.call("backup",{})
        self.call("restore",{"backup":snapshot},code=400)
        altered={**snapshot,"digest":"invalid"}
        self.call("restore",{"backup":altered,"confirmed":True},code=400)
        self.call("operation",{"id":op["id"],"status":"Tamamlandı","note":"Örnek kaydı sonuçlandırıldı"})
        self.call("restore",{"backup":snapshot,"confirmed":True})
        self.stop(self.server,self.thread)
        self.start()
        restored=self.call("desk-detail",{"kind":"operations","id":op["id"]})
        self.assertEqual(restored["item"]["status"],"Belge/bilgi bekliyor")
        self.assertEqual(restored["relations"]["missing"][0]["status"],"Kapandı")

    def test_routing_returns_and_two_way_service_link(self):
        op=self.setup_operation()
        self.assertEqual(self.call("route-review",{})["no_rule"],1)
        rule=self.call("route-rule",{"company":"Örnek Şirket","unit":"Muhasebe","kind":"Fiş","expected":"Selin",
                                     "reason":"Örnek doğrulanmış kural","confirmed":True})
        self.assertEqual(self.call("route-review",{})["created"],1)
        self.assertEqual(self.call("route-review",{})["existing"],1)
        result=self.call("desk-list",{"area":"routing"})["rows"][0]
        self.call("route-review",{"id":result["id"],"status":"Kapatma incelemesi önerildi"},code=400)
        self.call("route-review",{"id":result["id"],"status":"Yeniden yönlendirme önerildi","reason":"Kural dayanağı incelendi"})
        self.call("route-rule",{"id":rule["id"]})
        self.assertEqual(self.call("route-review",{})["no_rule"],1)
        self.service("ORNEK-kapanislar.csv","closures")
        self.service("ORNEK-ucretler.csv","charges")
        self.service("ORNEK-ucretler.csv","charges",400)
        findings=self.call("service-state",{})["findings"]
        fee=next(f for f in findings if f["amount"]==12000)
        self.assertEqual(fee["sub"],"005001")
        self.assertEqual(fee["row"]["source"]["row"],2)
        self.assertTrue(any(f["amount"] is None and f["charge_type"]=="Cihaz taksiti" for f in findings))
        case=self.call("return",{"operation":op["id"],"service":fee["id"],"date":"2026-03-15","currency":"TRY","asked":"120,00",
                                 "net":"100,00","vat":"20,00","gross":"120,00"})
        self.call("return",{"id":case["id"],"accepted":"100,00","response":"Kabul edildi","note":"=1+1"})
        doc=self.document("ORNEK-Tutar-Iadesi.pdf","Ödeme belgesi",operation=op["id"])
        self.call("service-evidence",{"id":fee["id"],"document":doc["id"]},code=400)
        self.call("service-evidence",{"id":fee["id"],"document":doc["id"],"confirmed":True})
        receipt={"id":case["id"],"document":doc["id"],"reference":"B001","kind":"Nakit iade","date":"2026-03-20",
                 "amount":"40,00","confirmed":True}
        self.assertEqual(self.call("receipt",receipt)["remaining"],6000)
        self.call("receipt",{**receipt,"kind":"İade faturası","reference":"B002"},code=400)
        linked=next(f for f in self.call("service-state",{})["findings"] if f["id"]==fee["id"])
        self.assertEqual(linked["case"],case["id"])
        self.assertEqual(linked["evidence"]["id"],doc["id"])
        case_detail=self.call("desk-detail",{"kind":"returns","id":case["id"]})
        self.assertEqual(case_detail["item"]["service"],fee["id"])
        self.assertEqual(case_detail["documents"][0]["id"],doc["id"])
        filters={"area":"returns","filters":{"status":"Kısmi gerçekleşme"},"columns":["title","date","cash","remaining","note"]}
        report=self.call("desk-report",filters)
        self.assertEqual(report["totals"]["TRY"]["remaining"],6000)
        impact=self.call("daily",{})["impact"]["money"]["TRY"]
        self.assertEqual((impact["found"],impact["asked"],impact["accepted"],impact["realized"],impact["collectible"]),(14000,12000,10000,4000,6000))
        book=load_workbook(BytesIO(self.call("desk-xlsx",filters,binary=True)))
        self.assertEqual(book.sheetnames,["Genel Özet","Detaylar"])
        details=book.worksheets[1]
        self.assertTrue(details["B2"].is_date)
        self.assertEqual((details["C2"].value,details["D2"].value,details["E2"].data_type),(40,60,"s"))
        self.assertEqual((details.freeze_panes,details.auto_filter.ref),("A2","A1:E2"))
        book.close()
        self.call("desk-preset",{"name":"Kısmi iadeler","filters":{"kind":"returns",**filters}})
        self.assertEqual(len(self.call("state")["presets"]),1)
        exec_book=load_workbook(BytesIO(self.call("executive-xlsx",{},binary=True)))
        self.assertEqual(exec_book.sheetnames,["Yönetici Özeti","Aksiyon ve Riskler","Açık Tutarlar"])
        exec_book.close()

    def test_import_operations_and_paginate_without_duplicate_rows(self):
        source=self.source("ORNEK-kaynak-A.csv")
        input={"source":source,"company":"Örnek Şirket","kind":"Fatura","unit":"Muhasebe"}
        self.assertEqual(self.call("operation-import",input)["added"],8)
        self.assertEqual(self.call("operation-import",input)["duplicates"],8)
        original=self.call("original-file",{"id":source},binary=True)
        self.assertEqual(original,(ROOT/"examples"/"ORNEK-kaynak-A.csv").read_bytes())
        for i in range(20):
            self.call("operation",{"company":"Örnek Şirket","title":"Örnek","kind":"Fiş","number":f"N{i}",
                                   "date":"2026-03-15","status":"İşlenmeyi bekliyor","example":True})
        result=self.call("desk-list",{"area":"operations","page":2})
        self.assertEqual((result["total"],result["page"],len(result["rows"])),(28,2,3))

    def test_cross_module_report_reuses_filters_and_excludes_monetary_totals(self):
        op=self.setup_operation()
        self.document("ORNEK-KDV2-Mart.pdf","KDV-2")
        self.call("return",{"operation":op["id"],"date":"2026-03-19","currency":"TRY","asked":"90,00"})
        outside={"company":"Örnek Şirket","title":"Mavi AŞ","kind":"Fiş","number":"Nisan","date":"2026-04-01",
                 "status":"Tamamlandı","note":"Test verisi","example":True}
        self.call("operation",outside)
        params={"area":"overview","group":"module","filters":{"period":"2026-03"},"columns":["module","name","date","status"]}
        data=self.call("desk-report",params)
        self.assertEqual(len(data["rows"]),3)
        self.assertEqual({r["area"] for r in data["rows"]},{"documents","operations","returns"})
        self.assertEqual(data["totals"],{})
        self.assertTrue(all(c[2]==1 for c in data["counts"]))
        saved=self.call("desk-preset",{"name":"Mart iş yükü","filters":{"kind":"overview",**params}})
        self.assertEqual(saved["filters"]["filters"],{"period":"2026-03"})
        book=load_workbook(BytesIO(self.call("desk-xlsx",params,binary=True)))
        self.assertEqual(book["Detaylar"].max_row,4)
        self.assertEqual(book["Detaylar"]["A1"].value,"Modül")
        self.assertTrue(book["Detaylar"]["C2"].is_date)
        book.close()

    def test_pilot_measurement_and_evidence_endpoints(self):
        self.service("ORNEK-kapanislar.csv","closures")
        self.service("ORNEK-ucretler.csv","charges")
        self.service("ORNEK-ucretler-kasim.csv","charges")
        before=self.call("daily",{})
        self.assertEqual(before["recurring"][0]["months"],["2026-10","2026-11"])
        finding=before["recurring"][0]["evidence"][-1]["id"]
        blob=self.call("audit-bundle",{"kind":"service","id":finding},binary=True)
        with ZipFile(BytesIO(blob)) as package:
            self.assertIn("SHA256SUMS.txt",package.namelist())
        body={"period":"2026-11","name":"Fatura kontrolü","baseline_seconds":"600","product_seconds":"300",
              "note":"Aynı veri ve çıktı","confirmed":True}
        self.call("pilot-measurement",body)
        self.call("service-review",{"id":finding,"status":"Geçerli ücret","reason":"Kullanıcı dayanağı kontrol etti."})
        after=self.call("daily",{})
        self.assertEqual(after["measurements"]["delta_seconds"],300)
        self.assertEqual(after["recurring"],[])
        reported=self.call("desk-report",{"area":"service","filters":{"status":"Geçerli ücret"}})
        self.assertEqual([item["id"] for item in reported["rows"]],[finding])


if __name__=="__main__":
    unittest.main(verbosity=2)

