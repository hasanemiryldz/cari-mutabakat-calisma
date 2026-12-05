"""Jury pilot acceptance rules with independent source and ZIP integrity checks."""

from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import sqlite3
import unittest
from zipfile import ZipFile

from control import compare
from desk_report import daily, open_findings
from file_reader import fingerprint
from pilot import evidence_bundle, measurement_report, record_measurement, recurring
from seed_demo import financial_source, seed
from service.api import review, view
from storage import backup_database
from tracking import follow
from workspace import adjustment, desk


def seeded():
    state = {"sources":{}, "runs":{}, "templates":{}, "follow":{}, "aliases":[], "evidence":{}}
    seed(state)
    return state


class JuryPilot(unittest.TestCase):
    def test_repeated_months_use_service_dates_and_original_rows(self):
        state = seeded()
        rows = recurring(state)
        self.assertEqual(len(rows), 1)
        [episode] = rows
        self.assertEqual((episode["sub"], episode["months"], episode["amount"], episode["unclaimed"]),
                         ("005001", ["2026-10", "2026-11"], 26500, 14500))
        self.assertEqual(episode["after_claim_count"], 1)
        new = next(r for r in episode["evidence"] if r["billed_after_claim"])
        self.assertEqual((new["month"], new["source"]["file"], new["source"]["row"]),
                         ("2026-11", "ORNEK-ucretler-kasim.csv", 2))
        self.assertNotIn("005002", {r["sub"] for r in rows})

    def test_reasoned_valid_charge_changes_actions_without_erasing_evidence(self):
        state = seeded()
        finding = next(f for f in view(state)["findings"] if f["amount"] == 12500)
        with self.assertRaises(ValueError):
            review(state, {"id":finding["id"],"status":"Geçerli ücret"})
        review(state, {"id":finding["id"],"status":"Geçerli ücret","reason":"Hizmet devamı sözleşmede teyit edildi."})
        self.assertEqual(recurring(state), [])
        self.assertEqual(daily(state)["impact"]["money"]["TRY"]["found"], 14000)
        self.assertFalse(any(a["id"] == finding["id"] for a in daily(state)["actions"]))
        changed = next(f for f in view(state)["findings"] if f["id"] == finding["id"])
        self.assertEqual(changed["tracking"]["history"][0]["event"], "Geçerli ücret")
        with ZipFile(BytesIO(evidence_bundle(state,{"kind":"service","id":finding["id"]}))) as bundle:
            self.assertIn("Hizmet devamı",bundle.read("kanit.json").decode("utf-8"))
        with self.assertRaisesRegex(ValueError, "geçerli ücret"):
            adjustment(state, {"service":finding["id"],"asked":"125,00"})
    
    def test_undetermined_service_charge_cannot_become_a_claim(self):
        state = seeded()
        uncertain = next(f for f in view(state)["findings"] if f["amount"] is None)
        with self.assertRaisesRegex(ValueError, "tutarı belirlenmiş"):
            adjustment(state, {"service":uncertain["id"],"asked":"10,00"})
    
    def test_evidence_package_has_exact_values_policy_and_verifiable_bytes(self):
        state = seeded()
        claim = next(iter(desk(state)["returns"].values()))
        params = {"kind":"returns","id":claim["id"]}
        with ZipFile(BytesIO(evidence_bundle(state,params))) as archive:
            self.assertEqual(set(archive.namelist()),{"OZET.txt","kanit.json","SHA256SUMS.txt"})
            record = json.loads(archive.read("kanit.json"))
            self.assertEqual((record["mode"],record["claim"]["cash"],record["claim"]["remaining"]),("Örnek veri",4000,6000))
            self.assertEqual(record["finding"]["row"]["source"]["row"],2)
            self.assertIsNone(record["evidence"][0]["archive_path"])
        with ZipFile(BytesIO(evidence_bundle(state,{**params,"include_originals":True}))) as archive:
            files = archive.namelist()
            self.assertEqual(sum(name.startswith("ozgun/") for name in files),3)
            for line in archive.read("SHA256SUMS.txt").decode().splitlines():
                digest, name = line.split("  ",1)
                self.assertEqual(fingerprint(archive.read(name)),digest)
            snap = json.loads(archive.read("kanit.json"))
            self.assertEqual({e["status"] for e in snap["evidence"]},{"Pakette"})
        source = state["service"]["originals"][record["finding"]["row"]["source"]["hash"]]
        source["content"] = "AA=="
        with ZipFile(BytesIO(evidence_bundle(state,{**params,"include_originals":True}))) as archive:
            snap = json.loads(archive.read("kanit.json"))
            self.assertEqual(snap["evidence"][0]["status"],"Kaynak parmak izi uyuşmuyor")
            self.assertIsNone(snap["evidence"][0]["archive_path"])

    def test_paired_time_preserves_negative_and_rejects_duplicate(self):
        state = seeded()
        body={"period":"2026-11","name":"Kasım kontrolü","baseline_seconds":"1200","product_seconds":"900",
              "note":"Aynı anonim veri ve aynı bitiş kontrolü","confirmed":True}
        self.assertIsNone(measurement_report(state)["delta_seconds"])
        record_measurement(state,body)
        with self.assertRaises(ValueError):
            record_measurement(state,{**body,"name":"  KASIM   KONTROLÜ "})
        with self.assertRaises(ValueError):
            record_measurement(state,{**body,"period":"2026-12","confirmed":False})
        record_measurement(state,{**body,"period":"2026-12","baseline_seconds":"400","product_seconds":"550"})
        self.assertEqual(measurement_report(state)["delta_seconds"],150)
        self.assertEqual(measurement_report(state)["rows"][0]["delta_seconds"],-150)
        self.assertEqual(daily(state)["measurements"]["count"],2)

    def test_accounting_bundle_includes_verified_corrective_run(self):
        state = seeded()
        first = next(iter(state["runs"].values()))
        row = next(r for r in first["results"] if r["token"]=="mavi aş")
        spec = first["spec"]
        new_file = financial_source(state,"ORNEK-kaynak-B-duzeltilmis.csv")
        payload = {**spec,"a":first["a"],"b":new_file,"statuses":",".join(spec["statuses"])}
        for role, coverage in spec["coverage"].items():
            payload[role+"_start"],payload[role+"_end"] = coverage
        corrected = compare(state,payload)
        decision=follow(state,{"run":first["id"],"id":row["id"],"status":"Açıklandı veya kapatıldı",
                      "corrected":True,"candidate":corrected["id"],"reason":"Kaynak dosyada düzeltme doğrulandı."})
        self.assertIn("farkın kapandığı doğrulandı",decision["verification"])
        packaged=evidence_bundle(state,{"kind":"accounting","run":first["id"],"id":row["id"]})
        with ZipFile(BytesIO(packaged)) as archive:
            snapshot=json.loads(archive.read("kanit.json"))
            self.assertEqual(snapshot["accounting"]["row"]["delta"],5000)
            self.assertEqual(snapshot["verified_followup"]["row"]["delta"],0)
            self.assertEqual(snapshot["verified_followup"]["run"],corrected["id"])
            self.assertTrue(any(e["role"]=="Doğrulama kaynağı B" and e["reference"]["rows"] for e in snapshot["evidence"]))

    def test_credit_note_does_not_enter_cash_and_offset_metric(self):
        state = seeded()
        claim = next(iter(desk(state)["returns"].values()))
        claim["receipts"][0]["kind"] = "İade faturası"
        totals = daily(state)["impact"]["money"]["TRY"]
        self.assertEqual((totals["realized"],totals["settled"],totals["credit_note"],totals["rate"]),(4000,0,4000,0))

    def test_new_period_keeps_earlier_open_findings(self):
        state={"runs":{
            "old":{"lineage":"k","spec":{"start":"2026-10-01","end":"2026-10-31"},"results":[{"id":"f1","result":"Tutar farkı"}]},
            "fixed":{"lineage":"k","spec":{"start":"2026-10-01","end":"2026-10-31"},"results":[{"id":"f2","result":"Tutar farkı"}]},
            "new":{"lineage":"k","spec":{"start":"2026-11-01","end":"2026-11-30"},"results":[{"id":"f3","result":"Tutar farkı"}]},
        },"follow":{}}
        self.assertEqual({r["id"] for _,r in open_findings(state)},{"f2","f3"})

    def test_invalid_database_does_not_publish_a_partial_backup(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)/"broken.sqlite3"
            path.write_bytes(b"not a database")
            with self.assertRaises(sqlite3.DatabaseError):
                backup_database(path)
            self.assertEqual(list(path.parent.joinpath("yedekler").iterdir()),[])


if __name__ == "__main__":
    unittest.main(verbosity=2)
