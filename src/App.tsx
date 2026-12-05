import React, { useMemo, useRef, useState } from "react";
import {
  FileSpreadsheet,
  CheckCircle2,
  Mail,
  Settings,
  Copy,
  ArrowLeft,
  ArrowRight,
  Sparkles,
  Eye,
  Trash2,
} from "lucide-react";
import {
  buildEmailDraft,
  ContactItem,
  CounterpartyResult,
  createSampleDataset,
  formatDateTR,
  formatMoney,
  LedgerRow,
  parseLedgerFile,
  reconcileLedgers,
  TrackingEntry,
} from "./reconcile";

type Page = "start" | "results" | "wizard" | "tracking" | "settings";

function loadLS<T>(key: string, fallback: T): T {
  try {
    const raw = localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : fallback;
  } catch {
    return fallback;
  }
}

export default function App() {
  const [page, setPage] = useState<Page>("start");
  const [banner, setBanner] = useState<{ text: string; tone?: "ok" | "warn" | "error" } | null>(null);
  const [busy, setBusy] = useState("");

  // Upload & comparison state
  const [fileA, setFileA] = useState<File | null>(null);
  const [fileB, setFileB] = useState<File | null>(null);
  const [parsedA, setParsedA] = useState<LedgerRow[] | null>(null);
  const [parsedB, setParsedB] = useState<LedgerRow[] | null>(null);
  const [company, setCompany] = useState(() => loadLS("mut_company", "Örnek Şirket A.Ş."));
  const [signature, setSignature] = useState(() => loadLS("mut_signature", "Muhasebe Birimi"));
  const [periodEnd, setPeriodEnd] = useState("2026-11-30");
  const [isDemo, setIsDemo] = useState(false);

  // Results & detail state
  const [results, setResults] = useState<CounterpartyResult[]>([]);
  const [search, setSearch] = useState("");
  const [selectedId, setSelectedId] = useState("");
  const [detailId, setDetailId] = useState("");
  const [showAiHint, setShowAiHint] = useState(false);
  const sourceRef = useRef<HTMLDivElement | null>(null);

  // 4-step email wizard state (preserved across Back/Forward)
  const [wizStep, setWizStep] = useState<2 | 3 | 4>(2);
  const [wizRowId, setWizRowId] = useState("");
  const [wizSubject, setWizSubject] = useState("");
  const [wizBody, setWizBody] = useState("");
  const [wizSelectedEmails, setWizSelectedEmails] = useState<string[]>([]);
  const [inlineEmail, setInlineEmail] = useState("");
  const [inlinePerson, setInlinePerson] = useState("");
  const [copiedFlag, setCopiedFlag] = useState(false);

  // Contacts & Tracking persisted in localStorage
  const [contacts, setContacts] = useState<ContactItem[]>(() => loadLS("mut_contacts", []));
  const [tracking, setTracking] = useState<TrackingEntry[]>(() => loadLS("mut_tracking", []));
  const [newContactKey, setNewContactKey] = useState("");
  const [newContactPerson, setNewContactPerson] = useState("");
  const [newContactEmail, setNewContactEmail] = useState("");

  const saveContacts = (next: ContactItem[]) => {
    setContacts(next);
    localStorage.setItem("mut_contacts", JSON.stringify(next));
  };
  const saveTracking = (next: TrackingEntry[]) => {
    setTracking(next);
    localStorage.setItem("mut_tracking", JSON.stringify(next));
  };

  const filteredResults = useMemo(() => {
    const q = search.trim().toLocaleLowerCase("tr");
    return results.filter((r) => !q || `${r.title} ${r.code}`.toLocaleLowerCase("tr").includes(q));
  }, [results, search]);

  const activeRow = useMemo(
    () => results.find((r) => r.id === (wizRowId || selectedId)) || results[0] || null,
    [results, wizRowId, selectedId]
  );

  const detailRow = useMemo(
    () => results.find((r) => r.id === detailId) || null,
    [results, detailId]
  );

  const diffSummary = useMemo(() => {
    const diffs = results.filter((r) => r.deltaKurus !== 0);
    const byCur: Record<string, number> = {};
    diffs.forEach((r) => {
      byCur[r.currency] = (byCur[r.currency] || 0) + Math.abs(r.deltaKurus);
    });
    const totalsText = Object.entries(byCur)
      .map(([c, amt]) => `${formatMoney(amt)} ${c}`)
      .join(" · ");
    return { count: diffs.length, totalsText };
  }, [results]);

  async function handleInspectFiles() {
    setBanner(null);
    if (!fileA || !fileB) {
      setBanner({ text: "Lütfen hem 'Bizim kayıtlarımız' hem 'Karşı tarafın kayıtları' dosyasını seçin.", tone: "error" });
      return;
    }
    setBusy("Dosyalar okunuyor ve sütunlar kontrol ediliyor…");
    try {
      const [a, b] = await Promise.all([parseLedgerFile(fileA), parseLedgerFile(fileB)]);
      setParsedA(a.rows);
      setParsedB(b.rows);
      setIsDemo(false);
      setBanner({
        text: `Dosyalar alındı. Bizim kayıtlarımız: ${a.rows.length} kayıt bulundu · Karşı tarafın kayıtları: ${b.rows.length} kayıt bulundu.`,
        tone: "ok",
      });
    } catch (err: any) {
      setBanner({ text: err?.message || "Dosyalar okunamadı. Lütfen Excel veya CSV biçimini kontrol edin.", tone: "error" });
    } finally {
      setBusy("");
    }
  }

  function handleRunCompare() {
    if (!parsedA || !parsedB) return;
    setBusy("Kayıtlar karşılaştırılıyor…");
    const res = reconcileLedgers(parsedA, parsedB, periodEnd);
    setResults(res);
    const firstDiff = res.find((r) => r.deltaKurus !== 0) || res[0];
    setSelectedId(firstDiff?.id || "");
    setDetailId("");
    setShowAiHint(false);
    setBusy("");
    setPage("results");
    setBanner({ text: `Karşılaştırma tamamlandı. ${res.length} firma incelendi.`, tone: "ok" });
  }

  function handleLoadDemo() {
    const demo = createSampleDataset();
    setCompany(demo.company);
    setPeriodEnd(demo.periodEnd);
    setIsDemo(true);
    const res = reconcileLedgers(demo.ours, demo.theirs, demo.periodEnd);
    setResults(res);
    const firstDiff = res.find((r) => r.deltaKurus !== 0) || res[0];
    setSelectedId(firstDiff?.id || "");
    setDetailId("");
    setShowAiHint(false);
    setPage("results");
    setBanner({ text: "Örnek kayıtlar yüklendi ve karşılaştırıldı. Aşağıdan bir firmayı inceleyebilir veya yanıt hazırlayabilirsiniz.", tone: "ok" });
  }

  function openWizardFor(row: CounterpartyResult) {
    const same = wizRowId === row.id;
    setSelectedId(row.id);
    setWizRowId(row.id);
    if (!same) {
      const draft = buildEmailDraft(row, company, signature);
      setWizSubject(draft.subject);
      setWizBody(draft.body);
      const matched = contacts.filter(
        (c) => c.key.toLocaleLowerCase("tr") === row.code.toLocaleLowerCase("tr") ||
               c.key.toLocaleLowerCase("tr") === row.title.toLocaleLowerCase("tr")
      );
      setWizSelectedEmails(matched.map((m) => m.email));
    }
    setWizStep(2);
    setPage("wizard");
    setBanner(null);
  }

  async function copyText() {
    const full = `Konu: ${wizSubject}\n\n${wizBody}`;
    try {
      await navigator.clipboard.writeText(full);
    } catch {
      const ta = document.createElement("textarea");
      ta.value = full;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
    }
    setCopiedFlag(true);
    setTimeout(() => setCopiedFlag(false), 2200);
    setBanner({ text: "Konu ve e-posta metni panoya kopyalandı. Gmail veya Outlook uygulamanıza yapıştırabilirsiniz.", tone: "ok" });
  }

  function saveToTracking() {
    if (!activeRow) return;
    const entry: TrackingEntry = {
      id: `${Date.now()}`,
      counterparty: activeRow.title,
      code: activeRow.code,
      to: wizSelectedEmails.join(", ") || "Kopyalanarak gönderildi",
      subject: wizSubject,
      body: wizBody,
      status: "Bilgi bekleniyor",
      createdAt: new Date().toLocaleString("tr-TR"),
      note: "",
    };
    saveTracking([entry, ...tracking]);
    setResults((prev) =>
      prev.map((r) => (r.id === activeRow.id && r.deltaKurus !== 0 ? { ...r, status: "Bilgi bekleniyor" } : r))
    );
    setPage("tracking");
    setBanner({ text: `${activeRow.title} için yanıt kaydı Yanıt Takibi listesine eklendi.`, tone: "ok" });
  }

  const matchedContacts = useMemo(() => {
    if (!activeRow) return [];
    const codeLow = activeRow.code.toLocaleLowerCase("tr");
    const titleLow = activeRow.title.toLocaleLowerCase("tr");
    return contacts.filter((c) => {
      const k = c.key.toLocaleLowerCase("tr");
      return k === codeLow || k === titleLow;
    });
  }, [contacts, activeRow]);

  const pageMeta: Record<Page, [string, string]> = {
    start: ["Mutabakat Başlat", "Bizim kayıtlarımızı ve karşı tarafın kayıtlarını seçin, farkları hemen görelim."],
    results: ["Sonuçlar", "Önce özeti görün, ardından bir firmayı inceleyin veya yanıt metnini hazırlayın."],
    wizard: ["Yanıtı Hazırla", "Adım adım kontrol edin; tek tıkla kopyalayıp kendi e-postanızdan gönderin."],
    tracking: ["Yanıt Takibi", "Hazırladığınız mutabakat metinlerini ve karşı taraf dönüşlerini takip edin."],
    settings: ["Ayarlar", "Şirket bilgisi, imza ve onaylı alıcı rehberini yönetin."],
  };

  const renderStepper = (stepNum: number) => {
    const steps = [
      [1, "Sonuçlar"],
      [2, "E-posta"],
      [3, "Alıcı"],
      [4, "Gönder"],
    ] as const;
    return (
      <ol className="stepper" aria-label="İlerleme adımları">
        {steps.map(([n, label]) => {
          const cls = n === stepNum ? "active" : n < stepNum ? "done" : "";
          return (
            <li
              key={n}
              className={cls}
              onClick={() => {
                if (n < stepNum) {
                  if (n === 1) setPage("results");
                  else {
                    setPage("wizard");
                    setWizStep(n as 2 | 3 | 4);
                  }
                }
              }}
            >
              <span>{n < stepNum ? "✓" : n}</span>
              <strong>{label}</strong>
            </li>
          );
        })}
      </ol>
    );
  };

  return (
    <div className="shell">
      <aside>
        <div className="brand">
          <div className="brand-mark">M</div>
          <div>
            Mutabakat
            <small>Cari Ekstre Aracı</small>
          </div>
        </div>
        <nav aria-label="Ana menü">
          <button aria-current={page === "start" ? "page" : undefined} onClick={() => setPage("start")}>
            <FileSpreadsheet size={18} /> Mutabakat Başlat
          </button>
          <button aria-current={page === "results" || page === "wizard" ? "page" : undefined} onClick={() => setPage("results")}>
            <CheckCircle2 size={18} /> Sonuçlar
          </button>
          <button aria-current={page === "tracking" ? "page" : undefined} onClick={() => setPage("tracking")}>
            <Mail size={18} /> Yanıt Takibi
          </button>
          <button aria-current={page === "settings" ? "page" : undefined} onClick={() => setPage("settings")}>
            <Settings size={18} /> Ayarlar
          </button>
        </nav>
        <div className="sidebar-foot">
          <span className="dot" /> Veriler tarayıcınızda kalır
        </div>
      </aside>

      <main>
        <header>
          <div>
            <h1>{pageMeta[page][0]}</h1>
            <p>{pageMeta[page][1]}</p>
          </div>
          <span className="pill">{isDemo ? "Örnek Veri Modu" : results.length ? `${results.length} Firma Yüklü` : "Hazır"}</span>
        </header>

        {busy && <div className="notice">{busy}</div>}
        {banner && <div className={`notice ${banner.tone || ""}`}>{banner.text}</div>}

        {/* 1. MUTABAKAT BAŞLAT */}
        {page === "start" && (
          <div className="panel">
            <h2>Hangi iki dosyayı karşılaştırmak istersiniz?</h2>
            <p className="muted">
              Excel (.xlsx) veya CSV dosyalarınızı seçin. İlk kez deniyorsanız hazır örnekle tek tıkla görebilirsiniz.
            </p>
            <div className="dropzone">
              <div className="grid-2">
                <label className="file-slot">
                  1. Bizim kayıtlarımız (.xlsx / .csv)
                  <input
                    type="file"
                    accept=".xlsx,.csv"
                    onChange={(e) => {
                      const f = e.target.files?.[0] || null;
                      setFileA(f);
                      setParsedA(null);
                    }}
                  />
                  <small>{fileA ? fileA.name : "Dosya seçilmedi"}</small>
                </label>
                <label className="file-slot">
                  2. Karşı tarafın kayıtları (.xlsx / .csv)
                  <input
                    type="file"
                    accept=".xlsx,.csv"
                    onChange={(e) => {
                      const f = e.target.files?.[0] || null;
                      setFileB(f);
                      setParsedB(null);
                    }}
                  />
                  <small>{fileB ? fileB.name : "Dosya seçilmedi"}</small>
                </label>
              </div>
              <div className="actions">
                <button className="btn btn-primary btn-lg" onClick={handleInspectFiles}>
                  Dosyaları karşılaştır
                </button>
                <button className="btn btn-ghost" onClick={handleLoadDemo}>
                  Örnekle dene
                </button>
                <button
                  className="btn btn-ghost"
                  onClick={() => {
                    setFileA(fileB);
                    setFileB(fileA);
                    setParsedA(null);
                    setParsedB(null);
                  }}
                >
                  Dosyaları yer değiştir
                </button>
              </div>
            </div>

            {parsedA && parsedB && (
              <div className="panel" style={{ marginTop: 18, background: "#f4fbf8", borderColor: "#9cc7ba" }}>
                <h3>Bilgiler doğru mu?</h3>
                <p className="muted">
                  Bizim kayıtlarımızda <strong>{parsedA.length} kayıt</strong>, karşı tarafın kayıtlarında{" "}
                  <strong>{parsedB.length} kayıt</strong> bulundu.
                </p>
                <div className="grid-2">
                  <label className="field">
                    Şirket adınız
                    <input type="text" value={company} onChange={(e) => setCompany(e.target.value)} />
                  </label>
                  <label className="field">
                    Dönem bitiş tarihi
                    <input type="date" value={periodEnd} onChange={(e) => setPeriodEnd(e.target.value)} />
                  </label>
                </div>
                <div className="footer-bar">
                  <button className="btn btn-ghost" onClick={() => { setParsedA(null); setParsedB(null); }}>
                    Vazgeç
                  </button>
                  <button className="btn btn-primary btn-lg" onClick={handleRunCompare}>
                    Karşılaştırmayı başlat <ArrowRight size={17} />
                  </button>
                </div>
              </div>
            )}
          </div>
        )}

        {/* 2. SONUÇLAR */}
        {page === "results" && (
          <>
            {renderStepper(1)}
            {!results.length ? (
              <div className="panel">
                <div className="empty-guide">
                  <strong>Henüz karşılaştırma sonucu yok.</strong>
                  <p className="muted">
                    Başlamak için kendi dosyalarınızı yükleyebilir veya hazır örnek kayıtlarla hemen deneyebilirsiniz.
                  </p>
                  <div className="actions">
                    <button className="btn btn-primary" onClick={() => setPage("start")}>
                      Dosya yükle
                    </button>
                    <button className="btn" onClick={handleLoadDemo}>
                      Örnekle dene
                    </button>
                  </div>
                </div>
              </div>
            ) : (
              <>
                <div className="panel">
                  <div className="row-between" style={{ marginBottom: 14 }}>
                    <div>
                      <h2 style={{ margin: 0 }}>Karşılaştırma Özeti</h2>
                      <p className="muted" style={{ margin: "4px 0 0" }}>
                        {company} · Dönem: {formatDateTR(periodEnd)}
                      </p>
                    </div>
                    <button
                      className="btn btn-primary btn-lg"
                      disabled={!activeRow}
                      onClick={() => activeRow && openWizardFor(activeRow)}
                    >
                      İleri: E-postayı hazırla <ArrowRight size={17} />
                    </button>
                  </div>

                  {diffSummary.count > 0 ? (
                    <div className="headline diff">
                      <strong>{diffSummary.count} fark bulundu.</strong> İncelenmesi gereken toplam tutar:{" "}
                      <strong>{diffSummary.totalsText}</strong>.
                      <small>Bir firmada "Farkı incele" ile nedeni görebilir veya "Yanıtı hazırla" ile hazır metni kopyalayabilirsiniz.</small>
                    </div>
                  ) : (
                    <div className="headline ok">
                      <strong>Tüm kayıtlar eşleşti.</strong> İncelenmesi gereken fark yok.
                      <small>İsterseniz bir firmayı seçip "Yanıtı hazırla" ile mutabakat teyit metnini alabilirsiniz.</small>
                    </div>
                  )}

                  <div className="legend">
                    <span><span className="badge badge-warn">İncelenmeli</span> Fark var, kontrol gerekiyor</span>
                    <span><span className="badge badge-info">Bilgi bekleniyor</span> Karşı taraftan dönüş bekleniyor</span>
                    <span><span className="badge badge-ok">Doğrulandı</span> Kayıtlar uyumlu</span>
                  </div>

                  <div style={{ maxWidth: 360, marginBottom: 10 }}>
                    <input
                      type="search"
                      placeholder="Firma adı veya kodu ara…"
                      value={search}
                      onChange={(e) => setSearch(e.target.value)}
                    />
                  </div>

                  <div className="table-wrap">
                    <table>
                      <thead>
                        <tr>
                          <th>Firma ve dönem</th>
                          <th className="num">Bizim kayıtlarımız</th>
                          <th className="num">Karşı tarafın kayıtları</th>
                          <th className="num">Fark</th>
                          <th>Durum</th>
                          <th className="act">İşlem</th>
                        </tr>
                      </thead>
                      <tbody>
                        {filteredResults.map((r) => {
                          const badgeCls =
                            r.status === "Doğrulandı"
                              ? "badge-ok"
                              : r.status === "Bilgi bekleniyor"
                              ? "badge-info"
                              : "badge-warn";
                          return (
                            <tr
                              key={r.id}
                              className={r.id === selectedId ? "selected" : ""}
                              onClick={() => setSelectedId(r.id)}
                            >
                              <td>
                                <strong>{r.title}</strong>
                                <br />
                                <small className="muted">{r.code} · {formatDateTR(r.period)}</small>
                              </td>
                              <td className="num">{formatMoney(r.oursKurus)} <small className="muted">{r.currency}</small></td>
                              <td className="num">{formatMoney(r.theirsKurus)} <small className="muted">{r.currency}</small></td>
                              <td className="num"><strong>{formatMoney(r.deltaKurus)}</strong> <small className="muted">{r.currency}</small></td>
                              <td>
                                <span className={`badge ${badgeCls}`}>{r.status}</span>
                                <br />
                                <small className="muted">{r.primaryReason}</small>
                              </td>
                              <td className="act" onClick={(e) => e.stopPropagation()}>
                                <button className="btn btn-primary" style={{ marginRight: 6 }} onClick={() => openWizardFor(r)}>
                                  Yanıtı hazırla
                                </button>
                                <button
                                  className="btn btn-ghost"
                                  onClick={() => {
                                    setDetailId(r.id);
                                    setShowAiHint(false);
                                  }}
                                >
                                  Farkı incele
                                </button>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>

                {/* 4 BÖLÜMLÜ FARK İNCELEME KARTI */}
                {detailRow && (
                  <div className="panel">
                    <div className="row-between">
                      <div>
                        <h2 style={{ margin: 0 }}>{detailRow.title}</h2>
                        <p className="muted" style={{ margin: "4px 0 0" }}>
                          {detailRow.code} · {formatDateTR(detailRow.period)}
                        </p>
                      </div>
                      <span className={`badge ${detailRow.status === "Doğrulandı" ? "badge-ok" : "badge-warn"}`}>
                        {detailRow.status}
                      </span>
                    </div>

                    <div className="diff-steps">
                      <div className="diff-step">
                        <h3>1. Ne bulundu?</h3>
                        <p>
                          Bizim kayıtlarımızda <strong>{formatMoney(detailRow.oursKurus)} {detailRow.currency}</strong>, karşı tarafın kayıtlarında{" "}
                          <strong>{formatMoney(detailRow.theirsKurus)} {detailRow.currency}</strong> görünüyor.{" "}
                          {detailRow.deltaKurus !== 0
                            ? `Arada ${formatMoney(Math.abs(detailRow.deltaKurus))} ${detailRow.currency} fark var (${detailRow.primaryReason}).`
                            : "İki kayıt birbiriyle uyumlu."}
                        </p>
                      </div>

                      <div className="diff-step">
                        <h3>2. Hangi kayıtlar bunu gösteriyor?</h3>
                        <p style={{ marginBottom: 8 }}>
                          <span className="badge badge-ok">Kayıtlardan Doğrulandı</span>{" "}
                          <small className="muted">Doğrudan yüklenen iki dosyadan çıkarılmıştır.</small>
                        </p>
                        {detailRow.docDiffs.length > 0 ? (
                          <div className="table-wrap">
                            <table>
                              <thead>
                                <tr>
                                  <th>Belge</th>
                                  <th>Durum</th>
                                  <th className="num">Bizim</th>
                                  <th className="num">Karşı taraf</th>
                                  <th>Açıklama</th>
                                </tr>
                              </thead>
                              <tbody>
                                {detailRow.docDiffs.map((d) => (
                                  <tr key={d.docNo}>
                                    <td><strong>{d.docNo}</strong></td>
                                    <td>{d.reason}</td>
                                    <td className="num">{formatMoney(d.oursKurus)}</td>
                                    <td className="num">{formatMoney(d.theirsKurus)}</td>
                                    <td>{d.explanation}</td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        ) : (
                          <p className="muted">Belgeler arasında tutarsızlık görünmüyor.</p>
                        )}
                        <div className="actions">
                          <button
                            className="btn btn-ghost"
                            onClick={() => sourceRef.current?.scrollIntoView({ behavior: "smooth" })}
                          >
                            <Eye size={16} /> Kaynağı gör
                          </button>
                        </div>
                      </div>

                      <div className="diff-step">
                        <h3>3. Ne henüz doğrulanmadı?</h3>
                        <ul>
                          {detailRow.deltaKurus !== 0 ? (
                            <li>Karşı tarafın yazılı teyidi henüz alınmadı; bu fark tek taraflı hata olarak kabul edilmez.</li>
                          ) : (
                            <li>Ek doğrulama gerektiren açık bir fark bulunmuyor.</li>
                          )}
                        </ul>
                      </div>

                      <div className="diff-step">
                        <h3>4. Şimdi ne yapılabilir?</h3>
                        <p>
                          {detailRow.deltaKurus !== 0
                            ? "Farka konu belgeleri içeren kısa bir mutabakat metni hazırlayıp karşı taraftan teyit isteyebilirsiniz."
                            : "Karşılıklı teyit için mutabıkız metnini kopyalayıp paylaşabilirsiniz."}
                        </p>
                        <div className="actions">
                          <button className="btn btn-primary btn-lg" onClick={() => openWizardFor(detailRow)}>
                            Yanıtı hazırla
                          </button>
                          <button className="btn" onClick={() => setShowAiHint(true)}>
                            <Sparkles size={16} /> Bu farkı açıkla
                          </button>
                        </div>

                        {showAiHint && (
                          <div className="ai-box">
                            <div className="row-between" style={{ marginBottom: 6 }}>
                              <strong>Otomatik Açıklama ve Öneri</strong>
                              <span className="badge badge-warn">Öneri · Doğrulanmamış</span>
                            </div>
                            <p>
                              {detailRow.docDiffs.length
                                ? detailRow.docDiffs.map((d) => d.explanation).join(" ")
                                : "Kayıtlar uyumlu görünüyor; karşı taraftan mutabıkız teyidi almanız yeterli."}
                            </p>
                            <div className="actions">
                              <button
                                className="btn btn-ghost"
                                onClick={() => sourceRef.current?.scrollIntoView({ behavior: "smooth" })}
                              >
                                <Eye size={15} /> Kaynağı gör
                              </button>
                            </div>
                          </div>
                        )}
                      </div>
                    </div>

                    <div ref={sourceRef} style={{ marginTop: 20 }}>
                      <h3>Dayanak Kayıt Satırları</h3>
                      <div className="grid-2">
                        <div>
                          <strong>Bizim kayıtlarımız ({detailRow.oursRows.length} satır)</strong>
                          <div className="table-wrap">
                            <table>
                              <thead><tr><th>Satır</th><th>Tarih</th><th>Belge</th><th className="num">Tutar</th></tr></thead>
                              <tbody>
                                {detailRow.oursRows.map((r) => (
                                  <tr key={`a-${r.rowNum}`}>
                                    <td>{r.rowNum}</td><td>{formatDateTR(r.date)}</td><td>{r.docNo}</td>
                                    <td className="num">{formatMoney(r.netKurus)} {r.currency}</td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        </div>
                        <div>
                          <strong>Karşı tarafın kayıtları ({detailRow.theirsRows.length} satır)</strong>
                          <div className="table-wrap">
                            <table>
                              <thead><tr><th>Satır</th><th>Tarih</th><th>Belge</th><th className="num">Tutar</th></tr></thead>
                              <tbody>
                                {detailRow.theirsRows.map((r) => (
                                  <tr key={`b-${r.rowNum}`}>
                                    <td>{r.rowNum}</td><td>{formatDateTR(r.date)}</td><td>{r.docNo}</td>
                                    <td className="num">{formatMoney(r.netKurus)} {r.currency}</td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        </div>
                      </div>
                    </div>
                  </div>
                )}
              </>
            )}
          </>
        )}

        {/* 3. E-POSTA SİHİRBAZI (2., 3., 4. ADIMLAR) */}
        {page === "wizard" && activeRow && (
          <>
            {renderStepper(wizStep)}

            {wizStep === 2 && (
              <div className="wizard-card">
                <h2 style={{ margin: "0 0 6px" }}>E-posta metni uygun mu?</h2>
                <p className="muted" style={{ margin: "0 0 18px" }}>
                  Firma adı, dönem ve tutarlar otomatik dolduruldu. Dilerseniz düzenleyip hemen kopyalayabilirsiniz.
                </p>

                <div className="context-strip">
                  <div><span>Firma</span><strong>{activeRow.title}</strong></div>
                  <div><span>Dönem</span><strong>{formatDateTR(activeRow.period)}</strong></div>
                  <div><span>Bizim kayıtlarımız</span><strong>{formatMoney(activeRow.oursKurus)} {activeRow.currency}</strong></div>
                  <div><span>Karşı tarafın kayıtları</span><strong>{formatMoney(activeRow.theirsKurus)} {activeRow.currency}</strong></div>
                  <div><span>Fark</span><strong>{formatMoney(activeRow.deltaKurus)} {activeRow.currency}</strong></div>
                </div>

                <label className="field" style={{ marginBottom: 14 }}>
                  Konu
                  <input type="text" value={wizSubject} onChange={(e) => setWizSubject(e.target.value)} />
                </label>
                <label className="field">
                  Mesaj
                  <textarea rows={12} value={wizBody} onChange={(e) => setWizBody(e.target.value)} />
                </label>

                <div className="footer-bar">
                  <button className="btn btn-ghost" onClick={() => setPage("results")}>
                    <ArrowLeft size={16} /> Geri: Sonuçlar
                  </button>
                  <div className="actions" style={{ margin: 0 }}>
                    <button className="btn btn-primary btn-lg" onClick={copyText}>
                      <Copy size={16} /> {copiedFlag ? "Kopyalandı ✓" : "Konu ve metni kopyala"}
                    </button>
                    <button className="btn btn-ghost" onClick={() => setWizStep(3)}>
                      İleri <ArrowRight size={16} />
                    </button>
                  </div>
                </div>
              </div>
            )}

            {wizStep === 3 && (
              <div className="wizard-card">
                <h2 style={{ margin: "0 0 6px" }}>Bu e-posta kime gönderilsin?</h2>
                <p className="muted" style={{ margin: "0 0 18px" }}>
                  <strong>{activeRow.title}</strong> için onaylı alıcı adresini seçin veya ekleyin.
                </p>

                {matchedContacts.length > 0 ? (
                  <div style={{ display: "grid", gap: 10, marginBottom: 16 }}>
                    {matchedContacts.map((c) => {
                      const checked = wizSelectedEmails.includes(c.email);
                      return (
                        <label key={c.id} className={`rcpt-card ${checked ? "selected" : ""}`}>
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() => {
                              setWizSelectedEmails((prev) =>
                                prev.includes(c.email) ? prev.filter((x) => x !== c.email) : [...prev, c.email]
                              );
                            }}
                          />
                          <div>
                            <strong>{c.email}</strong>
                            <br />
                            <small className="muted">{c.person || "Onaylı yetkili"}</small>
                          </div>
                        </label>
                      );
                    })}
                  </div>
                ) : (
                  <div className="notice warn">
                    <strong>Bu firma için kayıtlı onaylı e-posta adresi yok.</strong> Aşağıya yazıp kaydedebilir veya boş bırakıp yalnızca metni kopyalayabilirsiniz.
                  </div>
                )}

                <div className="grid-2" style={{ marginTop: 10 }}>
                  <label className="field">
                    Onaylı e-posta adresi ekle
                    <input
                      type="email"
                      placeholder="muhasebe@firma.com"
                      value={inlineEmail}
                      onChange={(e) => setInlineEmail(e.target.value)}
                    />
                  </label>
                  <label className="field">
                    Yetkili adı (isteğe bağlı)
                    <input
                      type="text"
                      placeholder="Örn. Ayşe Yılmaz"
                      value={inlinePerson}
                      onChange={(e) => setInlinePerson(e.target.value)}
                    />
                  </label>
                </div>

                <div className="footer-bar">
                  <button className="btn btn-ghost" onClick={() => setWizStep(2)}>
                    <ArrowLeft size={16} /> Geri: E-posta
                  </button>
                  <button
                    className="btn btn-primary btn-lg"
                    onClick={() => {
                      if (inlineEmail.trim()) {
                        const item: ContactItem = {
                          id: `${Date.now()}`,
                          key: activeRow.code,
                          title: activeRow.title,
                          person: inlinePerson.trim(),
                          email: inlineEmail.trim(),
                        };
                        saveContacts([item, ...contacts]);
                        if (!wizSelectedEmails.includes(item.email)) {
                          setWizSelectedEmails([...wizSelectedEmails, item.email]);
                        }
                        setInlineEmail("");
                        setInlinePerson("");
                      }
                      setWizStep(4);
                    }}
                  >
                    İleri <ArrowRight size={16} />
                  </button>
                </div>
              </div>
            )}

            {wizStep === 4 && (
              <div className="wizard-card">
                <h2 style={{ margin: "0 0 6px" }}>E-postayı göndermek istiyor musunuz?</h2>
                <p className="muted" style={{ margin: "0 0 16px" }}>
                  Metni tek tıkla kopyalayıp kendi e-posta uygulamanızdan gönderebilir veya takip listesine kaydedebilirsiniz.
                </p>

                <div className="summary-box">
                  <div className="summary-row">
                    <span>Alıcı</span>
                    <strong>{wizSelectedEmails.join(", ") || "Belirtilmedi (kopyalanarak gönderilecek)"}</strong>
                  </div>
                  <div className="summary-row">
                    <span>Konu</span>
                    <strong>{wizSubject}</strong>
                  </div>
                  <div className="summary-row">
                    <span>Mesaj</span>
                    <pre className="summary-pre">{wizBody}</pre>
                  </div>
                </div>

                <div className="footer-bar">
                  <button className="btn btn-ghost" onClick={() => setWizStep(3)}>
                    <ArrowLeft size={16} /> Geri: Alıcı
                  </button>
                  <div className="actions" style={{ margin: 0 }}>
                    <button className="btn btn-primary btn-lg" onClick={copyText}>
                      <Copy size={16} /> {copiedFlag ? "Kopyalandı ✓" : "Konu ve metni kopyala"}
                    </button>
                    <a
                      className="btn"
                      style={{ textDecoration: "none" }}
                      href={`mailto:${encodeURIComponent(wizSelectedEmails.join(","))}?subject=${encodeURIComponent(wizSubject)}&body=${encodeURIComponent(wizBody)}`}
                    >
                      <Mail size={16} /> E-posta uygulamasında aç
                    </a>
                    <button className="btn btn-ghost" onClick={saveToTracking}>
                      Yanıt takibine kaydet
                    </button>
                  </div>
                </div>
              </div>
            )}
          </>
        )}

        {/* 4. YANIT TAKİBİ */}
        {page === "tracking" && (
          <div className="panel">
            <div className="row-between" style={{ marginBottom: 12 }}>
              <h2 style={{ margin: 0 }}>Hazırlanan ve Gönderilen Yanıtlar</h2>
              <button className="btn btn-primary" onClick={() => setPage("results")}>
                Sonuçlara git
              </button>
            </div>
            {!tracking.length ? (
              <div className="empty-guide">
                <strong>Henüz kayıtlı bir yanıt yok.</strong>
                <p className="muted">
                  Sonuçlar ekranından bir firma seçip "Yanıtı hazırla" adımını tamamladığınızda kayıtlar burada görünür.
                </p>
              </div>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Firma ve alıcı</th>
                      <th>Konu</th>
                      <th>Durum</th>
                      <th>Tarih</th>
                    </tr>
                  </thead>
                  <tbody>
                    {tracking.map((t) => (
                      <tr key={t.id}>
                        <td>
                          <strong>{t.counterparty}</strong>
                          <br />
                          <small className="muted">{t.to}</small>
                        </td>
                        <td>{t.subject}</td>
                        <td>
                          <select
                            value={t.status}
                            onChange={(e) => {
                              const nextStatus = e.target.value as TrackingEntry["status"];
                              saveTracking(tracking.map((x) => (x.id === t.id ? { ...x, status: nextStatus } : x)));
                            }}
                          >
                            <option value="Bilgi bekleniyor">Bilgi bekleniyor</option>
                            <option value="Karşı taraf mutabık">Karşı taraf mutabık</option>
                            <option value="İtiraz etti">İtiraz etti</option>
                          </select>
                        </td>
                        <td>{t.createdAt}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}

        {/* 5. AYARLAR */}
        {page === "settings" && (
          <>
            <div className="panel">
              <h2>Şirket ve İmza Bilgileri</h2>
              <div className="grid-2">
                <label className="field">
                  Varsayılan şirket adı
                  <input
                    type="text"
                    value={company}
                    onChange={(e) => {
                      setCompany(e.target.value);
                      localStorage.setItem("mut_company", JSON.stringify(e.target.value));
                    }}
                  />
                </label>
                <label className="field">
                  E-posta imzası
                  <input
                    type="text"
                    value={signature}
                    onChange={(e) => {
                      setSignature(e.target.value);
                      localStorage.setItem("mut_signature", JSON.stringify(e.target.value));
                    }}
                  />
                </label>
              </div>
            </div>

            <div className="panel">
              <h2>Onaylı Alıcı Rehberi</h2>
              <p className="muted">Buraya eklediğiniz e-posta adresleri Yanıtı Hazırla adımında otomatik getirilir.</p>
              <div className="grid-2">
                <label className="field">
                  Cari kodu veya firma adı
                  <input
                    type="text"
                    placeholder="Örn. 120.01.002"
                    value={newContactKey}
                    onChange={(e) => setNewContactKey(e.target.value)}
                  />
                </label>
                <label className="field">
                  Yetkili adı
                  <input
                    type="text"
                    placeholder="Örn. Ayşe Yılmaz"
                    value={newContactPerson}
                    onChange={(e) => setNewContactPerson(e.target.value)}
                  />
                </label>
                <label className="field">
                  Onaylı e-posta adresi
                  <input
                    type="email"
                    placeholder="muhasebe@firma.com"
                    value={newContactEmail}
                    onChange={(e) => setNewContactEmail(e.target.value)}
                  />
                </label>
              </div>
              <div className="actions">
                <button
                  className="btn btn-primary"
                  onClick={() => {
                    if (!newContactKey.trim() || !newContactEmail.trim()) {
                      setBanner({ text: "Firma kodu/adı ve e-posta adresi gereklidir.", tone: "error" });
                      return;
                    }
                    saveContacts([
                      {
                        id: `${Date.now()}`,
                        key: newContactKey.trim(),
                        title: newContactKey.trim(),
                        person: newContactPerson.trim(),
                        email: newContactEmail.trim(),
                      },
                      ...contacts,
                    ]);
                    setNewContactKey("");
                    setNewContactPerson("");
                    setNewContactEmail("");
                    setBanner({ text: "Onaylı alıcı rehbere eklendi.", tone: "ok" });
                  }}
                >
                  Rehbere ekle
                </button>
              </div>

              {contacts.length > 0 && (
                <div className="table-wrap" style={{ marginTop: 14 }}>
                  <table>
                    <thead><tr><th>Cari / Firma</th><th>Yetkili</th><th>Onaylı e-posta</th><th></th></tr></thead>
                    <tbody>
                      {contacts.map((c) => (
                        <tr key={c.id}>
                          <td><strong>{c.key}</strong></td>
                          <td>{c.person || "—"}</td>
                          <td>{c.email}</td>
                          <td className="act">
                            <button
                              className="btn btn-ghost"
                              onClick={() => saveContacts(contacts.filter((x) => x.id !== c.id))}
                            >
                              <Trash2 size={15} /> Sil
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </>
        )}
      </main>
    </div>
  );
}
