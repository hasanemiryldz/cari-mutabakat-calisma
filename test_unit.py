"""Sunucu gerektirmeyen birim testleri: tutar okuma, CSV kodlaması, otomatik yedek ve etki ölçümü."""
from contextlib import closing
from io import BytesIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import sqlite3
import unittest

from openpyxl import Workbook, load_workbook

from desk_report import daily, executive_report, executive_workbook
from file_reader import money, read_file
from seed_demo import ROOT, seed
from storage import backup_database, transaction


class Reading(unittest.TestCase):
    def test_excel_float_noise_is_rounded_but_real_extra_decimals_are_rejected(self):
        self.assertEqual(money(0.1 + 0.2), 30)
        self.assertEqual(money(1133.2800000000002), 113328)
        self.assertEqual(money("1.234,50"), 123450)
        with self.assertRaises(ValueError):
            money(1.234)

    def test_windows_1254_csv_from_turkish_excel_is_read(self):
        text = (ROOT / "examples" / "ORNEK-kaynak-A.csv").read_text("utf-8-sig")
        _, _, header, rows = read_file("a.csv", text.encode("cp1254"))
        self.assertEqual(header[0], "Unvan")
        self.assertIn("Örnek Şirket", rows[0][1])
        self.assertEqual(rows[1][1][0], "  mavi   aş  ")

    def test_csv_delimiter_is_inferred_from_the_selected_header(self):
        source="Rapor bilgisi, dönem, para birimi\nUnvan;Tutar;Açıklama\nMavi AŞ;1.234,50;\"İlk, ikinci\"\n"
        _, _, fields, rows = read_file("a.csv", source.encode("cp1254"), heading=2)
        self.assertEqual(fields, ["Unvan","Tutar","Açıklama"])
        self.assertEqual(rows[0][:2], (3, ["Mavi AŞ","1.234,50","İlk, ikinci"]))

    def test_xlsx_amount_with_float_noise_is_imported_as_exact_kurus(self):
        book = Workbook()
        book.active.append(["Unvan", "Cari kod", "Kayıt tarihi", "Borç", "Alacak", "Para birimi"])
        book.active.append(["Örnek", "1", "05.10.2026", 0.1 + 0.2, 0, "TRY"])
        buffer = BytesIO()
        book.save(buffer)
        _, _, _, rows = read_file("a.xlsx", buffer.getvalue())
        self.assertEqual(money(rows[0][1][3]), 30)


class Backup(unittest.TestCase):
    def test_backup_is_taken_only_when_data_changed_and_old_copies_are_pruned(self):
        with TemporaryDirectory() as folder:
            db = Path(folder) / "pilot.sqlite3"
            self.assertIsNone(backup_database(db))
            transaction(db, lambda state: state.update(note="ilk"), True)
            first = backup_database(db)
            self.assertTrue(first.exists())
            self.assertIsNone(backup_database(db))
            changed = first.stat().st_mtime
            for step in range(3):
                transaction(db, lambda state, n=step: state.update(note=str(n)), True)
                os.utime(db, (changed + 10 * (step + 1), changed + 10 * (step + 1)))
                backup_database(db, keep=2)
            copies = sorted(db.parent.joinpath("yedekler").glob("pilot-*.sqlite3"))
            self.assertEqual(len(copies), 2)
            with closing(sqlite3.connect(copies[-1])) as copy:
                self.assertIn('"note": "2"', copy.execute("SELECT content FROM pilot").fetchone()[0])


class Impact(unittest.TestCase):
    def test_demo_workspace_reports_money_found_claimed_and_verified(self):
        with TemporaryDirectory() as folder:
            db = Path(folder) / "ornek.sqlite3"
            transaction(db, seed, True)
            daily_data = transaction(db, daily)
            result = daily_data["impact"]
            actions = daily_data["actions"]
        money_try = result["money"]["TRY"]
        self.assertEqual((money_try["found"], money_try["unclaimed"]), (26500, 14500))
        self.assertEqual((money_try["asked"], money_try["accepted"], money_try["reduced"]), (12000, 10000, 2000))
        self.assertEqual((money_try["realized"], money_try["collectible"], money_try["rate"]), (4000, 6000, 33))
        self.assertEqual(money_try["open_difference"], 6500 + 6500)
        self.assertEqual(result["process"]["missing_open"], 1)
        self.assertEqual(result["process"]["overdue"], 0)
        unclaimed = [a for a in actions if a["priority"] == "unclaimed"]
        self.assertEqual({(a["amount"],a["action"]) for a in unclaimed}, {(2000,"claim"),(12500,"claim")})

    def test_executive_workbook_contains_recovery_funnel_risks_and_open_items(self):
        with TemporaryDirectory() as folder:
            db = Path(folder) / "ornek.sqlite3"
            transaction(db, seed, True)
            payload = transaction(db, executive_report)
        book = load_workbook(BytesIO(executive_workbook(payload)))
        self.assertEqual(book.sheetnames, ["Yönetici Özeti", "Aksiyon ve Riskler", "Açık Tutarlar"])
        summary = book["Yönetici Özeti"]
        try_row = next(r for r in summary.iter_rows(values_only=True) if r[0] == "TRY")
        self.assertEqual((try_row[1], try_row[2], try_row[3], try_row[4], try_row[5], try_row[7], try_row[8]),
                         (265.0, 145.0, 120.0, 100.0, 40.0, 60.0, 33))
        risks = book["Aksiyon ve Riskler"]
        self.assertTrue(any(r[0] == "005001" and r[3] == 265.0 for r in risks.iter_rows(values_only=True)))
        book.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
