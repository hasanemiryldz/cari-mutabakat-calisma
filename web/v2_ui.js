"use strict";
/* Core UI wiring for Follow-up, Counterparty Packages, Closing Readiness, Evidence Bundles, Aliases, Settings, and Contextual Reports Dialog */

(function () {
  let lastResolvedCards = {};
  let lastWhatChanged = null;

  function activeActor() {
    return localStorage.getItem("muhasebe_actor") || "kullanici";
  }

  // 1. Contextual "Testler ve Raporlar" dialog (not a top-level menu)
  async function openReportsDialog() {
    const dlg = $("reports-dialog");
    const body = $("reports-dialog-body");
    if (!dlg || !body) return;
    body.innerHTML = '<p class="muted">Raporlar yükleniyor…</p>';
    dlg.showModal();
    try {
      const ov = await api("v2/reports-overview", {});
      body.innerHTML =
        '<h2>Testler ve Teslim Raporları</h2>' +
        '<div class="actions"><button type="button" id="dlg-run-tests-btn" class="primary">Kabul testlerini şimdi çalıştır (S01–S16)</button></div>' +
        '<div id="dlg-test-output"></div>' +
        '<p class="muted">Depodaki test dosyaları (' + (ov.test_files || []).length + '): ' + esc((ov.test_files || []).join(", ")) + '</p>' +
        '<details open><summary>TESLIM-RAPORU.md</summary><pre style="white-space:pre-wrap;max-height:360px;overflow:auto">' + esc(ov.teslim_raporu || "Henüz oluşturulmadı.") + '</pre></details>';
      $("dlg-run-tests-btn").onclick = action(async () => {
        $("dlg-test-output").innerHTML = notice("Testler çalışıyor…");
        const res = await api("v2/run-tests", {});
        $("dlg-test-output").innerHTML = notice(
          (res.ok ? "TÜM TESTLER GEÇTİ" : "TEST HATASI") + " (" + res.elapsed_s + " sn)",
          !res.ok
        ) + '<pre style="white-space:pre-wrap">' + esc(res.summary) + '</pre>';
      });
    } catch (err) {
      body.innerHTML = notice(err.message, true);
    }
  }

  // 2. Results screen: silently load rule-based resolution cards for Detail view
  async function loadResultsV2() {
    if (!current) return;
    try {
      const resolved = await api("v2/resolve", { run_id: current.id });
      lastResolvedCards = {};
      Object.values(resolved.cards || {}).flat().forEach(c => { lastResolvedCards[c.finding_id] = c; });
    } catch (_) {}
  }

  const prevLoadRun = window.loadRun;
  window.loadRun = async function (id) {
    await prevLoadRun(id);
    if (current) await loadResultsV2();
  };

  const prevShowDetail = window.showDetail;
  window.showDetail = async function (id, scroll = false) {
    await prevShowDetail(id, scroll);
    if (!current) return;
    const row = (current.results || []).find(r => r.id === id);
    const card = lastResolvedCards[id];
    const expObj = row?.explanation || {};
    const cur = row?.currency || "";
    const title = row?.title || card?.title || "Firma Detayı";

    const isMatch = row && (row.result === "Eşleşti" || row.result === "Tolerans içi");
    const statusBadge = isMatch
      ? '<span class="badge badge-due">Doğrulandı</span>'
      : (row?.status === "Karşı taraftan bilgi bekleniyor"
          ? '<span class="badge badge-info">Bilgi bekleniyor</span>'
          : '<span class="badge badge-unclaimed">İncelenmeli</span>');

    const whatFound = row
      ? 'Bizim kayıtlarımızda <strong>' + esc(money(row.a)) + ' ' + esc(cur) + '</strong>, ' +
        'karşı tarafın kayıtlarında <strong>' + esc(money(row.b)) + ' ' + esc(cur) + '</strong> görünüyor. ' +
        (row.delta ? 'Arada <strong>' + esc(money(row.delta)) + ' ' + esc(cur) + '</strong> fark var (' + esc(expObj.primary_label || row.result) + ').' : 'Tutarlar uyumlu.')
      : esc(card?.next_step || "");

    const unverifiedItems = [];
    if (expObj.unexplained_amount) {
      unverifiedItems.push("<strong>" + esc(money(expObj.unexplained_amount)) + " " + esc(cur) + "</strong> tutarındaki kısmın nedeni kayıtlarda otomatik eşleşmedi; ilgili belgelerin kontrolü gerekiyor.");
    }
    if (!isMatch) {
      unverifiedItems.push("Karşı tarafın yazılı teyidi henüz alınmadı; bu fark kesinleşmiş bir karşı taraf hatası olarak kabul edilmez.");
    }
    if (!unverifiedItems.length) {
      unverifiedItems.push("Ek doğrulama gerektiren açık bir fark bulunmuyor.");
    }

    const box = document.createElement("div");
    box.className = "panel wizard-panel diff-story-card";
    box.innerHTML =
      '<div class="daily-top"><div><h2>' + esc(title) + '</h2>' +
      '<p class="muted">' + esc(row?.token || "") + (row?.period ? ' · ' + esc(displayDate(row.period)) : '') + '</p></div>' +
      statusBadge + '</div>' +
      '<div class="diff-steps">' +
      '<div class="diff-step"><h3>1. Ne bulundu?</h3><p>' + whatFound + '</p></div>' +
      '<div class="diff-step"><h3>2. Hangi kayıtlar bunu gösteriyor?</h3>' +
      '<div id="diff-evidence-box"><p class="muted">İlgili belge kayıtları yükleniyor…</p></div>' +
      '<div class="actions"><button type="button" id="diff-see-source-btn" class="btn-ghost">Kaynağı gör</button></div></div>' +
      '<div class="diff-step"><h3>3. Ne henüz doğrulanmadı?</h3><ul>' + unverifiedItems.map(i => '<li>' + i + '</li>').join("") + '</ul></div>' +
      '<div class="diff-step"><h3>4. Şimdi ne yapılabilir?</h3>' +
      (card ? '<p>' + esc(card.next_step) + (card.required_document ? ' <br><small class="muted">Gerekli belge: ' + esc(card.required_document) + '</small>' : '') + '</p>' : '') +
      '<div class="actions">' +
      '<button type="button" class="primary btn-lg" data-detail-wizard="' + esc(id) + '">Yanıtı hazırla</button>' +
      '<button type="button" id="diff-explain-ai-btn">Bu farkı açıkla</button>' +
      '</div><div id="diff-ai-box" style="margin-top:12px"></div></div>' +
      '</div>' +
      (card ? '<details style="margin-top:14px"><summary>Ayrıntılar (paylaşım paketi ve kapanış koşulu)</summary>' +
        '<p class="muted" style="margin-top:8px">' + esc(card.closing_condition) + '</p>' +
        '<div class="actions"><button type="button" data-v2-package="' + esc(card.token) + '">Paylaşım paketi oluştur</button>' +
        '<button type="button" data-v2-package-xlsx="' + esc(card.token) + '" class="btn-ghost">Paket Excel indir</button></div></details>' : '');
    $("detail-view").prepend(box);

    const scrollToSources = () => {
      const target = $("detail-view").querySelector(".source-block");
      if (target) {
        target.scrollIntoView({ behavior: "smooth", block: "start" });
        target.classList.add("source-highlight");
        setTimeout(() => target.classList.remove("source-highlight"), 2000);
      }
    };
    box.querySelector("#diff-see-source-btn")?.addEventListener("click", scrollToSources);
    box.querySelector("[data-detail-wizard]")?.addEventListener("click", action(async () => {
      await window.startMailWizard(current.id, id);
    }));

    // Load deterministic evidence immediately for Section 2
    let cachedExplain = null;
    try {
      const rr = await api("ai-rank-reasons", { run: current.id, id });
      cachedExplain = rr;
      const exp = rr.explain;
      const evBox = $("diff-evidence-box");
      if (evBox) {
        if (exp && (exp.aday || []).length) {
          evBox.innerHTML =
            '<p style="margin:0 0 8px"><span class="badge badge-due">Kayıtlardan Doğrulandı</span> ' +
            '<small class="muted">Aşağıdaki belgeler doğrudan yüklediğiniz iki dosyadan çıkarılmıştır.</small></p>' +
            table(
              ["Belge", "Bulgu türü", "Tutar", "Açıklama"],
              txt(exp.aday.map(c => [c.belge || "—", exp.turler[c.tur] || c.tur, c.tutar == null ? "—" : money(c.tutar), c.aciklama]))
            );
        } else {
          evBox.innerHTML = '<p class="muted">Farkı tek başına açıklayan belirli bir belge eşleşmedi; aşağıdaki ham kayıt satırlarını inceleyebilirsiniz.</p>';
        }
      }
    } catch (_) {
      if ($("diff-evidence-box")) $("diff-evidence-box").innerHTML = '<p class="muted">Belge kayıtları aşağıda listelenmiştir.</p>';
    }

    // One-click "Bu farkı açıkla" (AI / automatic suggestion clearly distinguished from verified data)
    box.querySelector("#diff-explain-ai-btn")?.addEventListener("click", action(async () => {
      const out = $("diff-ai-box");
      if (!out) return;
      out.innerHTML = notice("Fark kayıtları inceleniyor ve açıklama hazırlanıyor…");
      const rr = cachedExplain || await api("ai-rank-reasons", { run: current.id, id });
      const exp = rr.explain || {};
      const items = (rr.available && (rr.siralama || []).length)
        ? rr.siralama.map(s => '<li><strong>' + esc(s.belge || s.tur) + ':</strong> ' + esc(s.aciklama) + '</li>').join("")
        : (exp.aday || []).slice(0, 3).map(c => '<li><strong>' + esc(c.belge || (exp.turler && exp.turler[c.tur]) || "Kayıt") + ':</strong> ' + esc(c.aciklama) + '</li>').join("");

      const summaryBody = items
        ? '<ul>' + items + '</ul>'
        : '<p>Bu fark için kayıt bazlı ek açıklama bulunamadı; karşı taraftan ilgili dönem ekstresini istemeniz önerilir.</p>';

      out.innerHTML =
        '<div class="ai-suggestion-box">' +
        '<div class="daily-top" style="margin-bottom:8px"><strong>Otomatik Açıklama ve Öneri</strong>' +
        '<span class="badge badge-unclaimed">Öneri · Doğrulanmamış</span></div>' +
        summaryBody +
        '<p class="muted" style="margin:6px 0 0"><strong>Önerilen işlem:</strong> ' + esc(card?.next_step || "Yanıtı hazırla ile karşı taraftan belge teyidi isteyin.") + '</p>' +
        '<div class="actions">' +
        '<button type="button" id="ai-see-source-btn" class="btn-ghost">Kaynağı gör</button>' +
        (rr.available && rr.suggestion_id
          ? '<button type="button" data-ai-fb="kabul" data-ai-sid="' + esc(rr.suggestion_id) + '">Faydalı</button>' +
            '<button type="button" data-ai-fb="red" data-ai-sid="' + esc(rr.suggestion_id) + '" class="btn-ghost">Uygun değil</button>'
          : '') +
        '</div></div>';
      out.querySelector("#ai-see-source-btn")?.addEventListener("click", scrollToSources);
    }));
  };

  // 3. E-posta Takibi Page (Sent emails, replies, reminders + open findings)
  async function renderFollowupPage() {
    const host = $("followup-view");
    if (!host) return;
    const [queueRes, overdueRes] = await Promise.all([
      api("v2/today-queue", {}),
      api("v2/overdue", {}),
    ]);
    const pkgs = state.packages || [];
    const overdueSet = new Set((overdueRes.overdue_items || []).map(x => x.package_id));

    const queueGroups = Object.entries(queueRes.queue || {}).map(([cur, cards]) =>
      '<h3>' + esc(cur) + ' Açık Farklar (' + cards.length + ')</h3>' +
      table(
        ["Cari", "Fark", "Sonraki adım", ""],
        cards.map(c => [
          '<strong>' + esc(c.title) + '</strong><br><small class="muted">' + esc(c.token) + '</small>',
          esc(money(c.delta) + " " + cur), esc(c.next_step),
          '<button type="button" data-open-finding="' + esc(c.finding_id) + '">İncele</button>'
        ])
      )
    ).join("") || empty("Açık fark bulunmuyor.");

    const pkgRows = pkgs.map(p => [
      esc(p.title + " (" + p.token + ")"),
      esc(money(p.expected_delta_kurus) + " " + p.currency),
      '<span class="badge ' + (overdueSet.has(p.id) ? "badge-overdue" : "badge-due") + '">' + esc(p.status + (overdueSet.has(p.id) ? " · Gecikmiş" : "")) + '</span>',
      esc(p.due_date || "—"),
      (p.status === "oluşturuldu" ? '<button type="button" data-mark-sent="' + esc(p.id) + '">Gönderildi</button> ' : '') +
      '<button type="button" data-import-resp="' + esc(p.id) + '" data-resp-cur="' + esc(p.currency) + '">Yanıt gir</button>'
    ]);

    host.innerHTML =
      '<div id="followup-mail-host"></div>' +
      '<div class="panel subtle-panel"><details>' +
      '<summary>Açık Farklar ve Paylaşım Paketleri</summary>' +
      '<div class="actions" style="margin-top:10px">' +
      '<button type="button" id="fu-bulk-zip-btn">Toplu paylaşım paketi indir (ZIP)</button>' +
      '<button type="button" id="fu-verify-demo-btn" class="btn-ghost">Demo düzeltmesini doğrula</button></div>' +
      queueGroups +
      '<hr class="divider"><h3>Karşı Taraf Paylaşım Paketleri</h3>' +
      '<label class="check"><input type="checkbox" id="fu-only-overdue"> Yalnızca gecikenleri göster</label>' +
      '<div id="fu-pkg-table">' + (pkgRows.length ? table(["Cari", "Fark", "Durum", "Hedef tarih", "İşlem"], pkgRows) : empty("Henüz paylaşım paketi oluşturulmadı.")) + '</div>' +
      '<div id="fu-resp-box"></div></details></div>';

    if (typeof window.renderMailTrackingSection === "function") {
      await window.renderMailTrackingSection($("followup-mail-host"));
    }

    $("fu-only-overdue").onchange = e => {
      const filtered = e.target.checked ? pkgs.filter(p => overdueSet.has(p.id)) : pkgs;
      const rows = filtered.map(p => [
        esc(p.title + " (" + p.token + ")"), esc(money(p.expected_delta_kurus) + " " + p.currency),
        esc(p.status), esc(p.due_date || "—"),
        '<button type="button" data-import-resp="' + esc(p.id) + '" data-resp-cur="' + esc(p.currency) + '">Yanıt gir</button>'
      ]);
      $("fu-pkg-table").innerHTML = rows.length ? table(["Cari", "Fark", "Durum", "Hedef tarih", "İşlem"], rows) : empty("Filtreye uyan paket yok.");
    };

    $("fu-bulk-zip-btn").onclick = action(async () => {
      const rid = current?.id || state.runs[0]?.id;
      if (!rid) throw new Error("Önce bir çalıştırma seçin.");
      saveBlob(await api("v2/bulk-packages-zip", { run_id: rid, actor: activeActor() }, true), "toplu-karsi-taraf-paketleri.zip");
      await refresh();
      await renderFollowupPage();
    });

    $("fu-verify-demo-btn").onclick = action(async () => {
      const res = await api("jury-demo/verify-fix", {});
      await refresh();
      alertUser("Düzeltme doğrulaması tamamlandı: " + (res.verified ? "Fark kapandı ✓" : "Hâlâ açık"));
    });
  }

  // 4. Closing Summary Page
  async function renderClosingPage() {
    const host = $("closing-view");
    if (!host) return;
    const run = current || state.runs[0];
    if (!run) {
      host.innerHTML =
        '<div class="panel wizard-panel"><div class="empty-guide">' +
        '<strong>Kapanış özeti henüz hazır değil.</strong>' +
        '<p class="muted">Kapanış durumunu görmek için önce iki dosyayı karşılaştırmanız gerekir.</p>' +
        '<div class="actions"><button type="button" class="primary" data-go="control">Mutabakat Başlat</button></div>' +
        '</div></div>';
      return;
    }
    const ready = await api("v2/closing-readiness", { company: run.spec.company, period_end: run.spec.end });
    const sc = ready.summary_counts || {};
    const cls = ready.ready ? "badge-due" : "badge-overdue";
    const blockersHtml = (ready.blockers || []).length
      ? '<ul>' + ready.blockers.map(b => '<li><span class="badge badge-overdue">Engelleyici</span> ' + esc(b.detail) + '</li>').join("") + '</ul>'
      : '<p class="notice">Mutabakat açısından engelleyici madde yok.</p>';
    const warningsHtml = (ready.warnings || []).length
      ? '<ul>' + ready.warnings.map(w => '<li><span class="badge badge-unclaimed">Uyarı</span> ' + esc(w.detail) + '</li>').join("") + '</ul>'
      : '<p class="muted">Uyarı yok.</p>';

    host.innerHTML =
      '<div class="panel wizard-panel"><div class="daily-top"><div><h2>' + esc(ready.company) + ' · ' + esc(displayDate(ready.period_end)) + '</h2>' +
      '<p class="muted">' + esc(ready.scope_note || "") + '</p></div>' +
      '<span class="badge ' + cls + '" style="font-size:.9rem;padding:6px 14px">' + esc(ready.status) + '</span></div>' +
      '<div class="kpi-strip">' +
      '<div class="kpi-card ' + (sc.open_findings ? "bad" : "ok") + '"><span>Açık fark</span><strong>' + (sc.open_findings ?? 0) + '</strong></div>' +
      '<div class="kpi-card ok"><span>Doğrulanan düzeltme</span><strong>' + (sc.verified_fixes ?? 0) + '</strong></div>' +
      '<div class="kpi-card warn"><span>Gerekçeli kabul</span><strong>' + (sc.justified_acceptances ?? 0) + '</strong></div>' +
      '<div class="kpi-card info"><span>Eksiz kapatılan</span><strong>' + (sc.missing_evidence_closed ?? 0) + '</strong></div></div>' +
      '<h3>Kapanışa Engel Maddeler</h3>' + blockersHtml +
      ((ready.warnings || []).length ? '<h3>Uyarılar</h3>' + warningsHtml : '') +
      '<div class="wizard-footer"><button type="button" data-go="results" class="btn-ghost">← Sonuçlara dön</button>' +
      '<button type="button" id="closing-zip-btn" class="primary btn-lg">Kanıt paketini indir (ZIP)</button></div></div>';

    $("closing-zip-btn").onclick = action(async () => {
      saveBlob(await api("v2/closing-bundle-zip", { company: run.spec.company, period_end: run.spec.end }, true), "mutabakat-kanit-paketi.zip");
    });
  }

  // 5. Settings Page (Mail/SMTP/IMAP/KVKK/Templates/Directory + Workspace Settings)
  async function renderSettingsPage() {
    const host = $("settings-view");
    if (!host) return;
    const sourcesHtml = state.sources.length ? table(
      ["Dosya", "Sayfa", "Satır", "İşlem"],
      state.sources.map(s => [
        esc(s.name), esc(s.sheet), esc(s.valid),
        '<button type="button" data-del-src="' + esc(s.id) + '">Sil…</button>'
      ])
    ) : empty("Kayıtlı çalışma dosyası yok.");

    const auditHtml = (state.audit_log || []).length ? table(
      ["Zaman", "Kişi", "İşlem", "Detay"],
      txt(state.audit_log.slice().reverse().slice(0, 30).map(e => [e.at, e.actor, e.action, e.detail]))
    ) : empty("İşlem geçmişi kaydı yok.");

    const aiState = await api("ai-state", {}).catch(() => ({ settings: { enabled: false, host: "http://127.0.0.1:11434", model: "qwen3:8b", timeout: 60 } }));
    const ais = aiState.settings || {};
    host.innerHTML =
      '<div id="settings-mail-host"></div>' +
      '<div class="panel subtle-panel"><details>' +
      '<summary>Çalışma Alanı, Yedekleme ve Kullanıcı Ayarları</summary>' +
      '<div class="grid" style="margin-top:12px">' +
      '<label>Kullanıcı adınız<input id="set-actor-input" value="' + esc(activeActor()) + '"></label>' +
      '<label>Yedekten geri yükle (.json)<input type="file" id="set-restore-file" accept=".json"></label></div>' +
      '<div class="actions">' +
      '<button type="button" id="set-backup-btn" class="primary">Yedek indir</button>' +
      '<button type="button" id="set-backup-v2-btn" class="btn-ghost">v2 Yedek indir</button>' +
      '<button type="button" id="set-verify-chain-btn" class="btn-ghost">Kayıt bütünlüğünü doğrula</button>' +
      '<button type="button" id="open-reports-btn" class="btn-ghost">Testler ve Raporlar</button></div>' +
      '<div id="set-status-out"></div>' +
      '<hr class="divider"><h3>Kayıtlı Kontrol Şablonları (' + state.templates.length + ')</h3>' +
      (state.templates.length ? table(["Şablon", "Şirket", "Gruplama", "Tolerans"], txt(state.templates.map(t => [t.name, t.spec.company, config.groups[t.spec.group] || t.spec.group, money(t.spec.tolerance)]))) : empty("Kayıtlı şablon yok.")) +
      '<hr class="divider"><h3>Çalışma Dosyaları</h3>' +
      sourcesHtml + '<div id="set-del-preview"></div>' +
      '<hr class="divider"><h3>Otomatik Yardımcı (İsteğe Bağlı)</h3>' +
      '<p class="muted">Fark açıklamalarını ve gelen yanıtları özetlemek için bilgisayarınızdaki yerel yardımcıyı açıp kapatabilirsiniz. Kayıtları kendiliğinden değiştirmez.</p>' +
      '<form id="ai-settings-form">' +
      '<label class="check"><input type="checkbox" name="enabled"' + (ais.enabled ? " checked" : "") + '> Otomatik yardımcıyı etkinleştir</label>' +
      '<details style="margin:8px 0"><summary>Bağlantı ayrıntıları</summary><div class="grid" style="margin-top:8px">' +
      '<label>Yerel bağlantı adresi<input name="host" value="' + esc(ais.host || "http://127.0.0.1:11434") + '"></label>' +
      '<label>Yardımcı profili<input name="model" value="' + esc(ais.model || "qwen3:8b") + '"></label>' +
      '<label>Bekleme süresi (sn)<input name="timeout" type="number" value="' + esc(ais.timeout || 60) + '"></label></div></details>' +
      '<div class="actions"><button>Yardımcı ayarlarını kaydet</button></div></form>' +
      '<hr class="divider"><details><summary>İşlem Geçmişi (Son 30)</summary>' + auditHtml + '</details>' +
      '</details></div>';

    if (typeof window.renderMailSettingsSection === "function") {
      await window.renderMailSettingsSection($("settings-mail-host"));
    }

    $("ai-settings-form").onsubmit = action(async () => {
      const f = $("ai-settings-form");
      const fd = getForm("ai-settings-form");
      await api("ai-settings", { host: fd.host, model: fd.model, timeout: +fd.timeout, enabled: f.elements.enabled.checked });
      alertUser("Fark Asistanı ayarları kaydedildi.");
    });
    $("set-actor-input").onchange = e => { localStorage.setItem("muhasebe_actor", e.target.value.trim() || "kullanici"); alertUser("Aktör güncellendi."); };
    $("set-backup-btn").onclick = action(async () => { saveBlob(await api("backup", {}, true), "mutabakat-calisma-alani-yedek.json"); });
    $("set-backup-v2-btn").onclick = action(async () => {
      const b = await api("v2/backup-v2", {});
      saveBlob(new Blob([JSON.stringify(b, null, 2)], { type: "application/json" }), "mutabakat-yedek-v2.json");
    });
    $("set-verify-chain-btn").onclick = action(async () => {
      const [logRes, dbRes] = await Promise.all([api("audit-verify", {}), api("v2/verify-chain", {})]);
      $("set-status-out").innerHTML = notice(
        "İşlem geçmişi: " + (logRes.valid ? "Tutarlı (" + logRes.count + " kayıt)" : "Bozuk") +
        " · SQLite zincir: " + (dbRes.valid ? "Tutarlı" : "Bozuk") + " (bütünlük kontrolüdür, hukuki imza değildir).",
        !logRes.valid || !dbRes.valid
      );
    });
    $("set-restore-file").onchange = action(async e => {
      const f = e.target.files[0]; if (!f) return;
      const parsed = JSON.parse(await f.text());
      if (parsed.schema_version) {
        await api("v2/restore-v2", { backup: parsed, actor: activeActor() });
      } else {
        await api("restore", { backup: parsed, confirmed: true });
      }
      await refresh();
      await renderSettingsPage();
      alertUser("Yedek başarıyla geri yüklendi.");
    });
  }

  // 6. Wire What-If, Intake, Alias Suggest & Preview on Control/Import screens
  function wireControlExtras() {
    const form = $("control-form");
    if (form && !$("v2-whatif-btn")) {
      const actions = form.querySelector(".actions");
      const btn = document.createElement("button");
      btn.type = "button"; btn.id = "v2-whatif-btn"; btn.textContent = "Kaydetmeden dene (Önizleme)";
      actions.appendChild(btn);
      const out = document.createElement("div"); out.id = "v2-whatif-out"; form.appendChild(out);
      btn.onclick = action(async () => {
        if (!state?.runs?.length) throw new Error("Önizleme için önce en az bir çalıştırma olmalı.");
        const baseId = current?.id || state.runs[0].id;
        const fd = getForm("control-form");
        const res = await api("v2/whatif", { base_run_id: baseId, overrides: { tolerance: fd.tolerance || "0", opening: fd.opening || "exclude", confirm: !!fd.confirm } });
        out.innerHTML = notice("Önizleme (kalıcı kayıt değiştirilmedi): " + res.changed_count + " sonuç değişirdi (" + res.elapsed_ms + " ms).");
      });
    }

    if ($("alias-suggest-btn")) {
      $("alias-suggest-btn").onclick = action(async () => {
        const fd = getForm("control-form");
        const company = fd.company || current?.spec?.company || state.runs[0]?.spec?.company || "";
        const group = fd.group || current?.spec?.group || "account";
        const aId = fd.a || current?.a || state.sources[0]?.id || "";
        const bId = fd.b || current?.b || state.sources[1]?.id || "";
        const res = await api("alias-suggest", { company, group, a: aId, b: bId });
        $("alias-suggestions").innerHTML = (res.suggestions || []).length
          ? table(
              ["A anahtarı", "B anahtarı", "Dayanak", "Kanıt", ""],
              res.suggestions.map(s => [
                esc(s.a), esc(s.b), esc(s.basis), esc(s.evidence),
                '<button type="button" data-fill-alias-a="' + esc(s.a) + '" data-fill-alias-b="' + esc(s.b) + '">Forma doldur</button>'
              ])
            )
          : notice("Bu kaynaklar için yeni eşleştirme önerisi bulunamadı.");
      });
    }

    if ($("alias-preview-btn")) {
      $("alias-preview-btn").onclick = action(async () => {
        const fd = getForm("control-form");
        const af = getForm("alias-form");
        const company = fd.company || current?.spec?.company || state.runs[0]?.spec?.company || "";
        const group = fd.group || current?.spec?.group || "account";
        const res = await api("alias-preview", { company, group, a: af.a, b: af.b });
        $("alias-suggestions").innerHTML = notice(res.summary);
      });
    }

    const step = $("import-step");
    if (step && !$("v2-intake-btn")) {
      const erpOpts = [["", "Otomatik algıla"], ...(config?.erp_profiles || []).map(p => [p.id, p.name])];
      const bar = document.createElement("div"); bar.className = "actions";
      bar.innerHTML =
        '<label style="display:inline-flex;align-items:center;gap:6px">ERP Şablonu: <select id="v2-erp-select">' + opt(erpOpts, "") + '</select></label>' +
        '<button type="button" id="v2-erp-btn">ERP sütunlarını eşle</button>' +
        '<button type="button" id="v2-intake-btn">Kirli veri temizliği önizle</button>' +
        '<button type="button" id="v2-intake-apply-btn" hidden>Düzeltilmiş yeni kopya oluştur</button>';
      step.appendChild(bar);
      const box = document.createElement("div"); box.id = "v2-intake-box"; step.appendChild(box);
      $("v2-erp-btn").onclick = action(async () => {
        if (!shown) throw new Error("Önce bir dosya önizleyin.");
        const det = await api("erp-detect", { header: shown.header, erp_id: $("v2-erp-select").value });
        Object.entries(det.mapping || {}).forEach(([field, idx]) => {
          const sel = $("mapping").querySelector('[data-field="' + field + '"]');
          if (sel) sel.value = String(idx);
        });
        box.innerHTML = notice("ERP şablonu uygulandı: " + (det.erp_name || "Otomatik") + " (" + Object.keys(det.mapping || {}).length + " alan eşlendi).");
      });
      let lastIntake = null;
      $("v2-intake-btn").onclick = action(async () => {
        if (!shown) throw new Error("Önce bir dosya önizleyin.");
        const body = importBody();
        const rows = (shown.rows || []).map(r => ({ number: r.number, cells: r.raw, formula_cols: [] }));
        lastIntake = { rows, mapping: body.mapping, source_id: shown.name, actor: activeActor() };
        const res = await api("v2/intake-preview", lastIntake);
        $("v2-intake-apply-btn").hidden = res.change_count === 0;
        box.innerHTML = notice("Önizleme: " + res.change_count + " hücre düzeltilebilir, " + res.remaining_issues.length + " kalan sorun.");
      });
      $("v2-intake-apply-btn").onclick = action(async () => {
        if (!lastIntake) return;
        const res = await api("v2/intake-apply", lastIntake);
        box.innerHTML = notice("Türetilmiş temiz kopya oluşturuldu (" + res.cleaned_source_id.slice(0, 8) + "). Özgün dosya korundu.");
      });
    }
  }

  window.onPageSwitch = function (page) {
    if (page === "followup") action(renderFollowupPage)();
    if (page === "closing") action(renderClosingPage)();
    if (page === "settings") action(renderSettingsPage)();
    if (page === "mail" && typeof window.showMail === "function") action(window.showMail)();
  };

  // Global delegated clicks
  document.addEventListener("click", e => {
    const t = e.target;
    if (t.id === "open-reports-btn") { e.preventDefault(); openReportsDialog(); return; }

    if (t.id === "v2-what-changed-btn") {
      action(async () => {
        if (!current) return;
        const oldId = current.prior || state.runs.find(r => r.id !== current.id)?.id;
        if (!oldId) throw new Error("Karşılaştırılacak önceki çalıştırma yok.");
        lastWhatChanged = await api("v2/what-changed", { old_run_id: oldId, new_run_id: current.id });
        const d = lastWhatChanged;
        $("v2-what-changed-out").innerHTML =
          '<div class="kpi-strip" style="margin-top:10px">' +
          '<div class="kpi-card bad"><span>Yeni</span><strong>' + d.new.length + '</strong></div>' +
          '<div class="kpi-card ok"><span>Kapanan (doğrulandı)</span><strong>' + d.closed_verified.length + '</strong></div>' +
          '<div class="kpi-card warn"><span>Artık görünmeyen (doğrulanmadı)</span><strong>' + (d.disappeared_unverified || []).length + '</strong></div>' +
          '<div class="kpi-card info"><span>Kısmen azalan</span><strong>' + d.improved.length + '</strong></div>' +
          '<div class="kpi-card warn"><span>Devam eden</span><strong>' + d.unchanged_aging.length + '</strong></div>' +
          '<div class="kpi-card bad"><span>Karşılaştırılamayan</span><strong>' + (d.uncomparable || []).length + '</strong></div></div>' +
          '<div class="actions"><button type="button" id="v2-wc-xlsx-btn">Ne değişti? Excel indir</button></div>';
      })(e);
      return;
    }

    if (t.id === "v2-wc-xlsx-btn" && lastWhatChanged) {
      action(async () => {
        saveBlob(await api("v2/what-changed-xlsx", { old_run_id: lastWhatChanged.old_run_id, new_run_id: lastWhatChanged.new_run_id }, true), "ne-degisti.xlsx");
      })(e);
      return;
    }

    const fillA = t.closest("[data-fill-alias-a]");
    if (fillA) {
      $("alias-form").elements.a.value = fillA.dataset.fillAliasA;
      $("alias-form").elements.b.value = fillA.dataset.fillAliasB;
      return;
    }

    const openF = t.closest("[data-open-finding]");
    if (openF) {
      action(async () => {
        switchPage("results");
        if (!current && state.runs[0]) await loadRun(state.runs[0].id);
        await showDetail(openF.dataset.openFinding, true);
      })(e);
      return;
    }

    const pkgBtn = t.closest("[data-v2-package]");
    if (pkgBtn) {
      action(async () => {
        const res = await api("v2/package", { run_id: current.id, token: pkgBtn.dataset.v2Package, actor: activeActor() });
        await refresh();
        alertUser("Paylaşım paketi oluşturuldu (ID: " + res.package.id.slice(0, 8) + "). Otomatik gönderim yapılmadı; Fark takibi ekranından 'Gönderildi' işaretleyebilirsiniz.");
      })(e);
      return;
    }

    const pkgX = t.closest("[data-v2-package-xlsx]");
    if (pkgX) {
      action(async () => {
        saveBlob(await api("v2/package-xlsx", { run_id: current.id, token: pkgX.dataset.v2PackageXlsx, actor: activeActor() }, true), "mutabakat-paylasim-paketi.xlsx");
        await refresh();
      })(e);
      return;
    }

    const sentBtn = t.closest("[data-mark-sent]");
    if (sentBtn) {
      action(async () => {
        await api("v2/package-mark-sent", { package_id: sentBtn.dataset.markSent, actor: activeActor() });
        await refresh();
        await renderFollowupPage();
        alertUser("Paket kullanıcı tarafından 'gönderildi' olarak işaretlendi.");
      })(e);
      return;
    }

    const respBtn = t.closest("[data-import-resp]");
    if (respBtn) {
      const pid = respBtn.dataset.importResp;
      const cur = respBtn.dataset.respCur || "TRY";
      $("fu-resp-box").innerHTML =
        '<h3>Karşı Taraf Yanıtı İçe Al (' + esc(pid.slice(0, 8)) + ')</h3>' +
        '<form id="fu-resp-form" class="grid">' +
        '<label>Karar<select name="decision"><option value="onay">Onay</option><option value="itiraz">İtiraz</option></select></label>' +
        '<label>Karşı taraf tutarı (kuruş)<input name="reported_amount_kurus" type="number" required value="0"></label>' +
        '<label>Para birimi<input name="currency" value="' + esc(cur) + '" readonly></label>' +
        '<label>Açıklama<input name="note" placeholder="Karşı taraf notu"></label>' +
        '<div class="actions"><button type="submit" class="primary">Yanıtı kaydet (bulguyu otomatik kapatmaz)</button></div></form>';
      $("fu-resp-form").onsubmit = action(async () => {
        const fd = getForm("fu-resp-form");
        const r = await api("v2/package-response", { package_id: pid, decision: fd.decision, reported_amount_kurus: +fd.reported_amount_kurus, currency: fd.currency, note: fd.note, actor: activeActor() });
        await refresh();
        await renderFollowupPage();
        alertUser("Yanıt kaydedildi." + (r.data_changed_warning ? " Uyarı: " + r.data_changed_warning : ""));
      });
      return;
    }

    const cpBtn = t.closest("[data-mail-copy-preview]");
    if (cpBtn && window._lastMailPreview) {
      action(async () => {
        const txt = window._lastMailPreview.subject + "\n\n" + window._lastMailPreview.body;
        if (navigator.clipboard) await navigator.clipboard.writeText(txt);
        cpBtn.textContent = "Kopyalandı ✓";
      })(e);
      return;
    }

    const qmBtn = t.closest("[data-mail-quick]");
    if (qmBtn) {
      action(async () => {
        const isSend = qmBtn.dataset.mailQuick === "send";
        const r = await api("mail-prepare", { run: qmBtn.dataset.run, ids: [qmBtn.dataset.row], actor: activeActor() });
        if (!r.drafts) throw new Error("Taslak üretilemedi: bu cari için onaylı e-posta adresi tanımlı değil veya bulgu kapalı.");
        if (isSend) {
          const s = await api("mail-send", { ids: r.draft_ids, actor: activeActor() });
          alertUser(s.sent ? (s.test ? "Test alıcısına gönderildi." : "E-posta gönderildi.") : "Gönderilemedi; Mutabakat e-postası ekranına bakın.", !s.sent);
        } else {
          alertUser("Taslak hazırlandı. Mutabakat e-postası ekranından inceleyip gönderebilirsiniz.");
        }
      })(e);
      return;
    }

    const aiFb = t.closest("[data-ai-fb]");
    if (aiFb) {
      action(async () => {
        await api("ai-feedback", { kind: "reasons", suggestion_id: aiFb.dataset.aiSid || "", decision: aiFb.dataset.aiFb, actor: activeActor() });
        alertUser("Öneri geri bildirimi kaydedildi (" + aiFb.dataset.aiFb + ").");
      })(e);
      return;
    }

    const delBtn = t.closest("[data-del-src]");
    if (delBtn) {
      action(async () => {
        const sid = delBtn.dataset.delSrc;
        const prev = await api("delete-source", { id: sid, confirmed: false });
        const sc = prev.preview;
        $("set-del-preview").innerHTML =
          '<div class="notice error"><strong>Silme kapsamı:</strong> ' + esc(sc.source_name) +
          ' · Etkilenen çalıştırma: ' + sc.runs + ', takip: ' + sc.followups + ', ek: ' + sc.evidence + ', paket: ' + sc.packages +
          '<br>' + esc(sc.note) +
          '<div class="actions"><button type="button" id="confirm-del-src-btn" class="primary">Geri alınamaz silmeyi onayla</button></div></div>';
        $("confirm-del-src-btn").onclick = action(async () => {
          await api("delete-source", { id: sid, confirmed: true, actor: activeActor() });
          await refresh();
          await renderSettingsPage();
          alertUser("Çalışma dosyası ve ilişkili aktif kayıtlar silindi.");
        });
      })(e);
      return;
    }
  });

  document.addEventListener("DOMContentLoaded", () => {
    wireControlExtras();
  });
})();
