"""Local HTTP acceptance checks and independent workbook verification."""
import base64
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import unquote
from urllib.request import Request, urlopen
import unittest

from openpyxl import Workbook, load_workbook

from app import ROOT, create_server
from control import AMBIG, DIFF, MATCH, ONLY_A, ONLY_B, QUALITY, SCOPE, SINGLE

OPTIONS=set(sys.argv[1:])


class Pilot(unittest.TestCase):
    def setUp(self):
        work=TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.db=Path(work.name)/"test.sqlite3"
        self.start()

    def start(self):
        self.server=create_server(0,self.db)
        self.thread=Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
        self.addCleanup(self.stop,self.server,self.thread)
        self.url=f"http://127.0.0.1:{self.server.server_port}"
        self.config=self.call("config")

    @staticmethod
    def stop(server,thread):
        if thread.is_alive():
            server.shutdown()
            server.server_close()
            thread.join()

    def call(self,path,body=None,code=200,binary=False,api=True):
        headers={"X-Kontrol-Token":self.config["token"]} if body is not None else {}
        req=Request(self.url+("/api/" if api else "/")+path,json.dumps(body).encode() if body is not None else None,headers)
        try:
            result=urlopen(req,timeout=5)
        except HTTPError as ex:
            result=ex
        with result:
            content=result.read()
            self.assertEqual(result.code,code,content[:900])
            return content if binary else json.loads(content)

    def stage(self,name,kind="movement",measure="net",heading=1,raw=None,sheet=None):
        raw=(ROOT/"examples"/name).read_bytes() if raw is None else raw
        body={"name":name,"data":base64.b64encode(raw).decode(),"kind":kind,"measure":measure,"heading":heading,
              "date_field":"date","example":True,"sheet":sheet}
        preview=self.call("preview",body)
        body["mapping"]={k:preview["header"].index(v) for k,v in self.config["fields"].items() if v in preview["header"]}
        return body,preview

    def source(self,name,**opts):
        body,_=self.stage(name,**opts)
        return self.call("import",body)["id"]

    def params(self,a,b="",**change):
        return {"a":a,"b":b,"start":"2026-10-01","end":"2026-10-31","a_start":"2026-10-01","a_end":"2026-10-31",
                "b_start":"2026-10-01","b_end":"2026-10-31","sign":"debit","opening":"exclude","bucket":"month",
                "group":"title","company":"Örnek Şirket","confirm":True,"tolerance":"0","tax_scope":"Örnek ortak kapsam",**change}

    def run_control(self,params):
        summary=self.call("run",params)
        return self.call("result",{"id":summary["id"]})

    def test_two_sources_tracking_template_and_excel(self):
        self.assertIn("Muhasebe Çalışma Alanı".encode(),self.call("",binary=True,api=False))
        a_body,_=self.stage("ORNEK-kaynak-A.csv")
        validation=self.call("validate",a_body)
        self.assertEqual((validation["valid"],validation["excluded"]),(8,[10]))
        a=self.call("import",a_body)["id"]
        dup_res = self.call("import", a_body)
        self.assertEqual((dup_res["id"], dup_res["duplicate"]), (a, True))
        b=self.source("ORNEK-kaynak-B.csv")
        scope=self.params(a,b)
        first=self.run_control(scope)
        self.assertEqual(first["id"],self.run_control(scope)["id"])
        self.assertEqual(len(self.call("state")["runs"]),1)
        by={(r["token"],r["currency"]):r for r in first["results"]}
        mavi=by["mavi aş","TRY"]
        self.assertEqual((mavi["a"],mavi["b"],mavi["delta"],mavi["rows_a"]),(90000,85000,5000,[3,4,5]))
        self.assertEqual(by["deniz ltd","TRY"]["delta"],-5000)
        self.assertEqual(by["sarı bakır","TRY"]["result"],ONLY_A)
        self.assertEqual(by["mercan tasarım","TRY"]["result"],ONLY_B)
        self.assertEqual(by["sedir ofis","EUR"]["result"],SCOPE)
        self.assertEqual(by["sedir ofis","USD"]["result"],SCOPE)
        self.assertEqual(by["kuzey tekstil","TRY"]["result"],AMBIG)
        self.assertIn("kuzey tekstil ltd",by["kuzey tekstil","TRY"]["suggestion"])
        detail=self.call("detail",{"run":first["id"],"id":mavi["id"]})
        self.assertEqual(detail["sources"]["a"]["rows"][0]["raw"][1],"0001")
        self.assertEqual(next(x for x in detail["links"] if x["document"]=="a-02")["result"],DIFF)
        report=self.call("report",{"run":first["id"],"pivot":"both"})
        total=next(r for r in report["totals"] if r["currency"]=="TRY")
        self.assertEqual((total["delta"],total["positive"],total["negative"]),(0,6500,-6500))
        account=self.run_control({**scope,"group":"both"})
        self.assertEqual(next(r for r in account["results"] if r["token"].endswith(" / 0002"))["result"],MATCH)
        alternate=self.run_control({**scope,"sign":"credit","opening":"include"})
        self.assertEqual(next(r for r in alternate["results"] if r["token"]=="mavi aş")["a"],-100000)
        self.assertEqual(next(r for r in self.run_control({**scope,"b_start":"2026-10-10"})["results"]
                              if r["token"]=="mavi aş")["result"],SCOPE)
        saved=self.call("save-template",{"run":first["id"],"name":"Aylık unvan kontrolü",
                                          "columns":["title","period","a","b","delta","note","source_a"]})
        update={"run":first["id"],"id":mavi["id"],"status":"Açıklandı veya kapatıldı","note":"=1+1","reason":"Örnek inceleme",
                "corrected":True,"evidence":{"name":"ornek.txt","data":"b3JuZWs="}}
        decision=self.call("follow",update)
        self.assertEqual(decision["verification"],"Sonraki kontrol bağlanmadı")
        newer_b=self.source("ORNEK-kaynak-B-duzeltilmis.csv")
        newer=self.run_control({**scope,"b":newer_b,"template":saved["id"]})
        self.assertEqual(newer["prior"],self.run_control({**scope,"b_start":"2026-10-10"})["id"])
        result=self.call("follow",{**update,"candidate":newer["id"]})
        self.assertEqual(result["verification"],"Sonraki veride farkın kapandığı doğrulandı")
        changed_period=self.run_control({**scope,"b":newer_b,"end":"2026-10-30"})
        self.assertIn("kapsam değişti",self.call("follow",{**update,"candidate":changed_period["id"]})["verification"])
        self.call("follow",{**update,"candidate":newer["id"]})
        self.stop(self.server,self.thread)
        self.start()
        persisted=self.call("detail",{"run":first["id"],"id":mavi["id"]})
        self.assertEqual(len(persisted["tracking"]["history"]),4)
        self.assertEqual(len(persisted["evidence"]),1)
        self.assertEqual(self.call("evidence",{"id":persisted["evidence"][0]["id"]},binary=True),b"ornek")
        download=Request(self.url+"/api/evidence",json.dumps({"id":persisted["evidence"][0]["id"]}).encode(),{"X-Kontrol-Token":self.config["token"]})
        with urlopen(download,timeout=5) as reply:
            self.assertIn("ornek.txt",unquote(reply.headers["Content-Disposition"]))
        self.call("alias",{"company":"Örnek Şirket","group":"title","a":"Kuzey Tekstil","b":"Kuzey Tekstil Ltd","approved":True})
        aliased=self.run_control(scope)
        self.assertEqual(next(r for r in aliased["results"] if r["token"]=="kuzey tekstil")["result"],MATCH)
        params={"run":first["id"],"query":"Mavi","result":DIFF,"columns":saved["columns"],"pivot":"both"}
        shown=self.call("report",params)
        self.assertEqual(len(shown["rows"]),1)
        excel=self.call("xlsx",params,binary=True)
        book=load_workbook(BytesIO(excel))
        self.assertEqual(book.sheetnames,["Genel Özet","Kontrol Detayları"])
        detail=book.worksheets[1]
        self.assertTrue(detail["B2"].is_date)
        self.assertEqual(detail["E2"].value,shown["rows"][0]["delta"]/100)
        self.assertEqual((detail["F2"].value,detail["F2"].data_type),("=1+1","s"))
        self.assertEqual((detail.freeze_panes,detail.auto_filter.ref),("A2","A1:G2"))
        book.close()
        if "--write-example" in OPTIONS:
            example=self.call("xlsx",{"run":first["id"],"pivot":"both"},binary=True)
            (ROOT.parent/"ORNEK-Muhasebe-Kontrol.xlsx").write_bytes(example)

    def test_balance_scope_quality_and_schema_changes(self):
        a=self.source("ORNEK-kaynak-A.csv")
        running=self.source("ORNEK-bakiye.csv",kind="running",measure="balance",heading=2)
        snapshot=self.source("ORNEK-bakiye.csv",kind="snapshot",measure="balance",heading=2)
        summary=self.run_control(self.params(running,opening="none"))
        self.assertEqual((summary["results"][0]["a"],summary["results"][0]["used_a"],summary["results"][0]["result"]),(91000,[5,6],SINGLE))
        self.assertEqual(self.run_control(self.params(snapshot,opening="none"))["results"][0]["result"],QUALITY)
        diff=self.run_control(self.params(a,running))
        self.assertTrue(any("farklı ölçülerdir" in reason for reason in diff["blocks"]))
        body,_=self.stage("ORNEK-sorunlu.csv")
        self.call("import",body,code=400)
        bad=self.call("import",{**body,"allow_partial":True})["id"]
        bad_run=self.run_control(self.params(a,bad))
        self.assertEqual(bad_run["issues"][0]["number"],6)
        self.assertTrue(all(x["delta"] is None and x["result"]==QUALITY for x in bad_run["results"]))
        single=self.run_control(self.params(a))
        template=self.call("save-template",{"run":single["id"],"name":"Hareket özeti"})
        self.call("apply-template",{"id":template["id"],"a":running},code=400)

    def test_xlsx_sheet_heading_and_running_same_day_without_order(self):
        b=Workbook()
        b.active.title="Kapak"
        b.active.append(["Örnek"])
        s=b.create_sheet("Hareket")
        s.append(["Ön bilgi"])
        s.append(["Unvan","Cari kod","Kayıt tarihi","Bakiye","Para birimi"])
        s.append(["Örnek",4,"31.10.2026",20,"TRY"])
        s.append(["Örnek",4,"31.10.2026",26,"TRY"])
        s["B3"].number_format=s["B4"].number_format="0000"
        buf=BytesIO()
        b.save(buf)
        payload,preview=self.stage("ORNEK-hareket.xlsx",kind="running",measure="balance",heading=2,sheet="Hareket",raw=buf.getvalue())
        self.assertEqual(preview["pages"],["Kapak","Hareket"])
        self.assertEqual(preview["rows"][0]["raw"][1],"0004")
        source=self.call("import",payload)["id"]
        run=self.run_control(self.params(source,opening="none",group="account"))
        self.assertEqual(run["results"][0]["result"],QUALITY)
        self.assertIsNone(run["results"][0]["a"])


if __name__=="__main__":
    unittest.main(argv=[sys.argv[0],"-v"])

