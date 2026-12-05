import * as XLSX from "xlsx";

export interface LedgerRow {
  rowNum: number;
  code: string;
  title: string;
  date: string;
  docNo: string;
  debitKurus: number;
  creditKurus: number;
  netKurus: number;
  currency: string;
}

export interface DocDiff {
  docNo: string;
  reason: string;
  oursKurus: number | null;
  theirsKurus: number | null;
  currency: string;
  explanation: string;
}

export interface CounterpartyResult {
  id: string;
  code: string;
  title: string;
  period: string;
  currency: string;
  oursKurus: number;
  theirsKurus: number;
  deltaKurus: number;
  result: "Eşleşti" | "Tutar farkı" | "Yalnız bizim kayıtlarımızda" | "Yalnız karşı tarafın kayıtlarında";
  status: "Doğrulandı" | "İncelenmeli" | "Bilgi bekleniyor";
  primaryReason: string;
  docDiffs: DocDiff[];
  oursRows: LedgerRow[];
  theirsRows: LedgerRow[];
}

export interface ContactItem {
  id: string;
  key: string;
  title: string;
  person: string;
  email: string;
}

export interface TrackingEntry {
  id: string;
  counterparty: string;
  code: string;
  to: string;
  subject: string;
  body: string;
  status: "Bilgi bekleniyor" | "Karşı taraf mutabık" | "İtiraz etti";
  createdAt: string;
  note: string;
}

const fmtTR = new Intl.NumberFormat("tr-TR", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

export function formatMoney(kurus: number | null | undefined): string {
  if (kurus == null) return "—";
  return fmtTR.format(kurus / 100);
}

export function formatDateTR(iso: string): string {
  if (!iso) return "—";
  const parts = iso.split("-");
  return parts.length === 3 ? `${parts[2]}.${parts[1]}.${parts[0]}` : iso;
}

function normHeader(v: unknown): string {
  return String(v ?? "")
    .trim()
    .toLocaleLowerCase("tr")
    .replace(/ı/g, "i")
    .replace(/ğ/g, "g")
    .replace(/ü/g, "u")
    .replace(/ş/g, "s")
    .replace(/ö/g, "o")
    .replace(/ç/g, "c")
    .replace(/[^a-z0-9]/g, "");
}

function parseKurus(raw: unknown): number {
  if (typeof raw === "number" && Number.isFinite(raw)) {
    return Math.round(raw * 100);
  }
  const s = String(raw ?? "").trim().replace(/\s+/g, "");
  if (!s) return 0;
  const lastComma = s.lastIndexOf(",");
  const lastDot = s.lastIndexOf(".");
  let clean = s;
  if (lastComma > lastDot) {
    clean = s.replace(/\./g, "").replace(",", ".");
  } else if (lastDot > lastComma && lastComma !== -1) {
    clean = s.replace(/,/g, "");
  } else if (lastComma !== -1) {
    clean = s.replace(",", ".");
  }
  const n = Number(clean.replace(/[^0-9.-]/g, ""));
  return Number.isFinite(n) ? Math.round(n * 100) : 0;
}

function parseDateISO(raw: unknown): string {
  if (typeof raw === "number" && raw > 25000 && raw < 80000) {
    const dt = new Date(Math.round((raw - 25569) * 86400 * 1000));
    return dt.toISOString().slice(0, 10);
  }
  const s = String(raw ?? "").trim();
  if (/^\d{4}-\d{2}-\d{2}/.test(s)) return s.slice(0, 10);
  const m = s.match(/^(\d{1,2})[./-](\d{1,2})[./-](\d{4})/);
  if (m) {
    return `${m[3]}-${m[2].padStart(2, "0")}-${m[1].padStart(2, "0")}`;
  }
  return s.slice(0, 10) || "2026-11-30";
}

export async function parseLedgerFile(file: File): Promise<{ rows: LedgerRow[]; fileName: string }> {
  const buf = await file.arrayBuffer();
  const wb = XLSX.read(buf, { type: "array" });
  const sheet = wb.Sheets[wb.SheetNames[0]];
  const grid = XLSX.utils.sheet_to_json<unknown[]>(sheet, { header: 1, defval: "" });
  if (grid.length < 2) {
    throw new Error(`"${file.name}" dosyasında okunabilir veri satırı bulunamadı. Başlık ve kayıt satırlarını kontrol edin.`);
  }

  const header = (grid[0] as unknown[]).map(normHeader);
  const findCol = (keys: string[]) => header.findIndex((h) => keys.some((k) => h.includes(k)));

  const cCode = findCol(["carikod", "hesapkod", "kod", "vkn", "vergi", "account"]);
  const cTitle = findCol(["unvan", "firma", "cariad", "cari", "musteri", "tedarikci", "title", "name"]);
  const cDate = findCol(["tarih", "date", "donem"]);
  const cDoc = findCol(["belge", "fatura", "fis", "evrak", "doc", "no"]);
  const cDebit = findCol(["borc", "debit"]);
  const cCredit = findCol(["alacak", "credit"]);
  const cAmount = findCol(["tutar", "bakiye", "net", "amount"]);
  const cCur = findCol(["para", "doviz", "pb", "currency"]);

  if (cTitle === -1 && cCode === -1) {
    throw new Error(`"${file.name}" dosyasında firma/cari sütunu bulunamadı. Dosyanızda 'Unvan' veya 'Cari Kodu' başlığı olduğundan emin olun.`);
  }
  if (cDebit === -1 && cCredit === -1 && cAmount === -1) {
    throw new Error(`"${file.name}" dosyasında tutar sütunu bulunamadı. Dosyanızda 'Borç', 'Alacak' veya 'Tutar' sütunu olduğundan emin olun.`);
  }

  const rows: LedgerRow[] = [];
  for (let i = 1; i < grid.length; i++) {
    const r = grid[i] as unknown[];
    const title = String(cTitle >= 0 ? r[cTitle] : r[cCode] ?? "").trim();
    const code = String(cCode >= 0 ? r[cCode] : title).trim();
    if (!title && !code) continue;
    const debitKurus = cDebit >= 0 ? parseKurus(r[cDebit]) : 0;
    const creditKurus = cCredit >= 0 ? parseKurus(r[cCredit]) : 0;
    const netKurus =
      cDebit >= 0 || cCredit >= 0
        ? debitKurus - creditKurus
        : parseKurus(r[cAmount]);
    const currency = String(cCur >= 0 ? r[cCur] : "TRY").trim().toUpperCase() || "TRY";
    rows.push({
      rowNum: i + 1,
      code: code || title,
      title: title || code,
      date: cDate >= 0 ? parseDateISO(r[cDate]) : "2026-11-30",
      docNo: String(cDoc >= 0 ? r[cDoc] : `SATIR-${i + 1}`).trim() || `SATIR-${i + 1}`,
      debitKurus,
      creditKurus,
      netKurus,
      currency,
    });
  }
  if (!rows.length) {
    throw new Error(`"${file.name}" dosyasında geçerli muhasebe satırı bulunamadı.`);
  }
  return { rows, fileName: file.name };
}

export function reconcileLedgers(
  oursRows: LedgerRow[],
  theirsRows: LedgerRow[],
  periodEnd: string
): CounterpartyResult[] {
  type Bucket = { code: string; title: string; currency: string; ours: LedgerRow[]; theirs: LedgerRow[] };
  const map = new Map<string, Bucket>();

  const keyOf = (r: LedgerRow) => `${normHeader(r.code || r.title)}__${r.currency}`;

  for (const r of oursRows) {
    const k = keyOf(r);
    if (!map.has(k)) map.set(k, { code: r.code, title: r.title, currency: r.currency, ours: [], theirs: [] });
    map.get(k)!.ours.push(r);
  }
  for (const r of theirsRows) {
    const k = keyOf(r);
    if (!map.has(k)) map.set(k, { code: r.code, title: r.title, currency: r.currency, ours: [], theirs: [] });
    const b = map.get(k)!;
    if (!b.title) b.title = r.title;
    b.theirs.push(r);
  }

  const results: CounterpartyResult[] = [];
  for (const [id, b] of map.entries()) {
    const oursKurus = b.ours.reduce((s, x) => s + x.netKurus, 0);
    const theirsKurus = b.theirs.reduce((s, x) => s + x.netKurus, 0);
    const deltaKurus = oursKurus - theirsKurus;

    const oursDocs = new Map<string, { total: number; count: number }>();
    const theirsDocs = new Map<string, { total: number; count: number }>();
    for (const r of b.ours) {
      const prev = oursDocs.get(r.docNo) || { total: 0, count: 0 };
      oursDocs.set(r.docNo, { total: prev.total + r.netKurus, count: prev.count + 1 });
    }
    for (const r of b.theirs) {
      const prev = theirsDocs.get(r.docNo) || { total: 0, count: 0 };
      theirsDocs.set(r.docNo, { total: prev.total + r.netKurus, count: prev.count + 1 });
    }

    const docDiffs: DocDiff[] = [];
    const allDocs = new Set([...oursDocs.keys(), ...theirsDocs.keys()]);
    for (const docNo of allDocs) {
      const o = oursDocs.get(docNo);
      const t = theirsDocs.get(docNo);
      if (o && !t) {
        docDiffs.push({
          docNo,
          reason: "Yalnız bizim kayıtlarımızda",
          oursKurus: o.total,
          theirsKurus: null,
          currency: b.currency,
          explanation: `${docNo} belgesi bizim kayıtlarımızda ${formatMoney(o.total)} ${b.currency} olarak görünüyor; karşı tarafın kayıtlarında yer almıyor.`,
        });
      } else if (!o && t) {
        docDiffs.push({
          docNo,
          reason: "Yalnız karşı tarafın kayıtlarında",
          oursKurus: null,
          theirsKurus: t.total,
          currency: b.currency,
          explanation: `${docNo} belgesi karşı tarafın kayıtlarında ${formatMoney(t.total)} ${b.currency} olarak görünüyor; bizim kayıtlarımızda yer almıyor.`,
        });
      } else if (o && t && o.total !== t.total) {
        const dupNote = t.count > o.count || o.count > t.count ? " (mükerrer kayıt olasılığı)" : "";
        docDiffs.push({
          docNo,
          reason: `Aynı belge farklı tutar${dupNote}`,
          oursKurus: o.total,
          theirsKurus: t.total,
          currency: b.currency,
          explanation: `${docNo} belgesinde bizim tutarımız ${formatMoney(o.total)} ${b.currency}, karşı taraf tutarı ${formatMoney(t.total)} ${b.currency}.`,
        });
      }
    }

    let result: CounterpartyResult["result"] = "Eşleşti";
    if (deltaKurus !== 0) {
      if (!b.theirs.length) result = "Yalnız bizim kayıtlarımızda";
      else if (!b.ours.length) result = "Yalnız karşı tarafın kayıtlarında";
      else result = "Tutar farkı";
    }

    results.push({
      id,
      code: b.code,
      title: b.title,
      period: periodEnd,
      currency: b.currency,
      oursKurus,
      theirsKurus,
      deltaKurus,
      result,
      status: deltaKurus === 0 ? "Doğrulandı" : "İncelenmeli",
      primaryReason: deltaKurus === 0 ? "Kayıtlar uyumlu" : (docDiffs[0]?.reason || "Bakiye tutarları farklı"),
      docDiffs,
      oursRows: b.ours,
      theirsRows: b.theirs,
    });
  }

  return results.sort((a, b) => Math.abs(b.deltaKurus) - Math.abs(a.deltaKurus));
}

export function buildEmailDraft(
  row: CounterpartyResult,
  company: string,
  signature: string
): { subject: string; body: string } {
  const periodStr = formatDateTR(row.period);
  const sig = signature.trim() || company;
  const replyDate = new Date();
  replyDate.setDate(replyDate.getDate() + 7);
  const replyStr = formatDateTR(replyDate.toISOString().slice(0, 10));

  if (row.deltaKurus === 0) {
    return {
      subject: `${company} – ${periodStr} cari hesap mutabakatı: mutabıkız`,
      body: [
        `Sayın ${row.title} yetkilisi,`,
        ``,
        `${company} olarak ${periodStr} dönemi cari hesap mutabakatını tamamladık.`,
        ``,
        `MUTABAKAT ÖZETİ`,
        `- Bizim kayıtlarımıza göre bakiye: ${formatMoney(row.oursKurus)} ${row.currency}`,
        `- Karşı taraf kayıtlarına göre bakiye: ${formatMoney(row.theirsKurus)} ${row.currency}`,
        `- Sonuç: Mutabıkız`,
        ``,
        `Karşılıklı teyit için bu e-postayı ${replyStr} tarihine kadar "Mutabıkız" ifadesiyle yanıtlamanızı rica ederiz.`,
        ``,
        `Saygılarımızla,`,
        sig,
      ].join("\n"),
    };
  }

  const docsText = row.docDiffs.length
    ? row.docDiffs.map((d) => `- ${d.docNo} (${d.reason}): ${d.explanation}`).join("\n")
    : "- Detaylı ekstre karşılaştırması ekte / yukarıdaki özet doğrultusundadır.";

  return {
    subject: `${company} – ${periodStr} cari hesap mutabakatı: fark bulunmaktadır`,
    body: [
      `Sayın ${row.title} yetkilisi,`,
      ``,
      `${company} olarak ${periodStr} dönemi cari hesap mutabakatını tamamladık; iki kayıt arasında fark tespit ettik.`,
      ``,
      `MUTABAKAT ÖZETİ`,
      `- Bizim kayıtlarımıza göre bakiye: ${formatMoney(row.oursKurus)} ${row.currency}`,
      `- Karşı taraf kayıtlarına göre bakiye: ${formatMoney(row.theirsKurus)} ${row.currency}`,
      `- Fark: ${formatMoney(Math.abs(row.deltaKurus))} ${row.currency}`,
      `- Sonuç: Mutabık değiliz`,
      ``,
      `DEĞERLENDİRME`,
      `Farkın başlıca nedeni "${row.primaryReason}" olarak görünmektedir. Kesinleşme için belgelerin karşılıklı kontrolü gerekmektedir.`,
      ``,
      `FARKA KONU BELGELER`,
      docsText,
      ``,
      `Farkın netleştirilebilmesi için yukarıdaki belgeleri kayıtlarınızla karşılaştırmanızı, ilgili belge veya açıklama bilgisini ${replyStr} tarihine kadar bizimle paylaşmanızı rica ederiz.`,
      ``,
      `Saygılarımızla,`,
      sig,
    ].join("\n"),
  };
}

export function createSampleDataset(): {
  company: string;
  periodEnd: string;
  ours: LedgerRow[];
  theirs: LedgerRow[];
} {
  const ours: LedgerRow[] = [
    { rowNum: 2, code: "120.01.001", title: "Anadolu Gıda A.Ş.", date: "2026-11-05", docNo: "FAT-2026-101", debitKurus: 1170000, creditKurus: 0, netKurus: 1170000, currency: "TRY" },
    { rowNum: 3, code: "120.02.001", title: "Bosphorus Trade GmbH", date: "2026-11-10", docNo: "INV-2026-08", debitKurus: 150000, creditKurus: 0, netKurus: 150000, currency: "EUR" },
    { rowNum: 4, code: "120.01.002", title: "Marmara Lojistik Ltd.", date: "2026-11-12", docNo: "FAT-2026-205", debitKurus: 1200000, creditKurus: 0, netKurus: 1200000, currency: "TRY" },
    { rowNum: 5, code: "120.01.003", title: "Ege Ambalaj San. A.Ş.", date: "2026-11-15", docNo: "FAT-2026-301", debitKurus: 600000, creditKurus: 0, netKurus: 600000, currency: "TRY" },
    { rowNum: 6, code: "120.01.003", title: "Ege Ambalaj San. A.Ş.", date: "2026-11-24", docNo: "FAT-2026-302", debitKurus: 450000, creditKurus: 0, netKurus: 450000, currency: "TRY" },
    { rowNum: 7, code: "120.01.004", title: "Kuzey Teknoloji A.Ş.", date: "2026-11-18", docNo: "FAT-2026-410", debitKurus: 180000, creditKurus: 0, netKurus: 180000, currency: "TRY" },
  ];
  const theirs: LedgerRow[] = [
    { rowNum: 2, code: "120.01.001", title: "Anadolu Gıda A.Ş.", date: "2026-11-05", docNo: "FAT-2026-101", debitKurus: 1170000, creditKurus: 0, netKurus: 1170000, currency: "TRY" },
    { rowNum: 3, code: "120.02.001", title: "Bosphorus Trade GmbH", date: "2026-11-10", docNo: "INV-2026-08", debitKurus: 150000, creditKurus: 0, netKurus: 150000, currency: "EUR" },
    { rowNum: 4, code: "120.01.002", title: "Marmara Lojistik Ltd.", date: "2026-11-12", docNo: "FAT-2026-205", debitKurus: 1000000, creditKurus: 0, netKurus: 1000000, currency: "TRY" },
    { rowNum: 5, code: "120.01.003", title: "Ege Ambalaj San. A.Ş.", date: "2026-11-15", docNo: "FAT-2026-301", debitKurus: 600000, creditKurus: 0, netKurus: 600000, currency: "TRY" },
    { rowNum: 6, code: "120.01.004", title: "Kuzey Teknoloji A.Ş.", date: "2026-11-18", docNo: "FAT-2026-410", debitKurus: 180000, creditKurus: 0, netKurus: 180000, currency: "TRY" },
    { rowNum: 7, code: "120.01.004", title: "Kuzey Teknoloji A.Ş.", date: "2026-11-18", docNo: "FAT-2026-410", debitKurus: 180000, creditKurus: 0, netKurus: 180000, currency: "TRY" },
  ];
  return { company: "Örnek Şirket A.Ş.", periodEnd: "2026-11-30", ours, theirs };
}
