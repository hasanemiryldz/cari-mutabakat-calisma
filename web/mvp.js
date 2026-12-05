"use strict";
/* Quick Reconcile (Drag-and-Drop, Swap A/B, Confirm), Results Explanations, Period Rollover, and Unexplained Report */

(function () {
  let quickStartTs = null;
  let quickFiles = { a: null, b: null };
  let quickProfile = null;

  function paintQuickNames() {
    if ($("quick-name-a")) $("quick-name-a").textContent = quickFiles.a ? quickFiles.a.name : "Dosya seçilmedi";
    if ($("quick-name-b")) $("quick-name-b").textContent = quickFiles.b ? quickFiles.b.name : "Dosya seçilmedi";
  }

  function invalidateConfirm() {
    if ($("quick-confirm-card")) $("quick-confirm-card").hidden = true;
    quickProfile = null;
  }

  function bindSlotDrop(slotEl, role) {
    if (!slotEl) return;
    slotEl.ondragover = e => { e.preventDefault(); e.stopPropagation(); slotEl.classList.add("dragover"); };
    slotEl.ondragleave = () => slotEl.classList.remove("dragover");
    slotEl.ondrop = e => {
      e.preventDefault();
      e.stopPropagation();
      slotEl.classList.remove("dragover");
      const file = [...(e.dataTransfer?.files || [])].find(f => /\.(csv|xlsx)$/i.test(f.name));
      if (!file) { alertUser("Yalnızca .xlsx veya .csv dosyası bırakabilirsiniz.", true); return; }
      if (!quickStartTs) quickStartTs = performance.now();
      quickFiles[role] = file;
      paintQuickNames();
      invalidateConfirm();
      alertUser(role.toUpperCase() + " kaynağı seçildi: " + file.name);
    };
  }

  function initQuickReconcile() {
    const dz = $("quick-dropzone");
    const fa = $("quick-file-a");
    const fb = $("quick-file-b");
    if (!dz || !fa || !fb) return;

    const markStart = () => { if (!quickStartTs) quickStartTs = performance.now(); };

    fa.onchange = () => { markStart(); quickFiles.a = fa.files[0] || null; paintQuickNames(); invalidateConfirm(); };
    fb.onchange = () => { markStart(); quickFiles.b = fb.files[0] || null; paintQuickNames(); invalidateConfirm(); };

    bindSlotDrop($("drop-slot-a"), "a");
    bindSlotDrop($("drop-slot-b"), "b");

    dz.ondragover = e => { e.preventDefault(); dz.classList.add("dragover"); };
    dz.ondragleave = () => dz.classList.remove("dragover");
    dz.ondrop = e => {
      e.preventDefault();
      dz.classList.remove("dragover");
      markStart();
      const dropped = [...(e.dataTransfer?.files || [])].filter(f => /\.(csv|xlsx)$/i.test(f.name));
      if (dropped.length >= 2) {
        quickFiles.a = dropped[0];
        quickFiles.b = dropped[1];
        paintQuickNames();
        invalidateConfirm();
        alertUser("İki dosya alındı: A = " + dropped[0].name + ", B = " + dropped[1].name + ". Yer değiştir veya tahmin et ile devam edin.");
        action(runQuickInspect)();
      } else if (dropped.length === 1) {
        if (!quickFiles.a) { quickFiles.a = dropped[0]; paintQuickNames(); invalidateConfirm(); alertUser("A kaynağı seçildi: " + dropped[0].name + ". Şimdi B dosyasını bırakın."); }
        else { quickFiles.b = dropped[0]; paintQuickNames(); invalidateConfirm(); alertUser("B kaynağı seçildi: " + dropped[0].name); action(runQuickInspect)(); }
      } else {
        alertUser("Yalnızca .xlsx veya .csv dosyası bırakabilirsiniz.", true);
      }
    };

    $("quick-swap-btn").onclick = () => {
      const tmp = quickFiles.a;
      quickFiles.a = quickFiles.b;
      quickFiles.b = tmp;
      paintQuickNames();
      invalidateConfirm();
      alertUser("A ve B kaynakları yer değiştirildi.");
    };

    $("quick-inspect-btn").onclick = action(runQuickInspect);

    $("quick-demo-btn").onclick = action(async () => {
      const res = await api("jury-demo/load", {});
      await refresh();
      $("run-choice").value = res.run.id;
      await loadRun(res.run.id);
      switchPage("results");
      alertUser("Kurgusal Jüri Demosu yüklendi (" + res.company + ").");
    });
  }

  async function runQuickInspect() {
    if (!quickFiles.a || !quickFiles.b) throw new Error("Lütfen A ve B kaynak dosyalarını seçin veya sürükleyip bırakın.");
    if (!quickStartTs) quickStartTs = performance.now();
    const encA = await encode(quickFiles.a, 10);
    const encB = await encode(quickFiles.b, 10);
    const q = await api("quick-inspect", { file_a: encA, file_b: encB });
    quickProfile = { encA, encB, q };

    const inf = q.inferred;
    const missingHtml = (q.missing_confirmations || []).length
      ? notice("Eksik veya onay gereken bilgi: " + q.missing_confirmations.join(" · "), true) : "";
    const dupHtml = (q.a.duplicates?.length || q.b.duplicates?.length)
      ? notice("Uyarı: Aynı dosya daha önce yüklenmiş. İsterseniz yeniden çalıştırabilirsiniz; sessizce birleştirilmez.") : "";
    const sampleA = (q.a.sample_rows || []).slice(0, 3);
    const sampleHtml = sampleA.length
      ? '<details style="margin-top:8px"><summary>Örnek kayıt önizlemesi (A: ' + esc(q.a.name) + ' · ' + esc(q.a.meta?.encoding || "") + ')</summary>' +
        table(["Satır", ...q.a.header], txt(sampleA.map(r => [r.number, ...q.a.header.map((_, i) => r.raw[i] || "")]))) + '</details>' : "";

    $("quick-confirm-card").hidden = false;
    $("quick-confirm-card").innerHTML =
      '<h3>Kapsam ve Eşleme Onay Kartı</h3>' +
      '<p class="muted">Dosya, başlık, sütun eşlemesi ve bakış açısını inceleyip onaylayın. Onaylanmadan kesin sonuç üretilmez.</p>' +
      missingHtml + dupHtml +
      '<div class="grid">' +
      '<label>Şirket (zorunlu)<input id="qc-company" value="' + esc(inf.company) + '" required placeholder="Şirket adını girin"></label>' +
      '<label>Cari gruplama<select id="qc-group">' + opt(Object.entries(config.groups), inf.group) + '</select></label>' +
      '<label>Başlangıç<input id="qc-start" type="date" value="' + esc(inf.start) + '" required></label>' +
      '<label>Bitiş<input id="qc-end" type="date" value="' + esc(inf.end) + '" required></label>' +
      '<label>B kaynağı bakış açısı<select id="qc-persp">' +
      opt([["same", "Aynı yönlü ikinci kaynak"], ["counterparty", "Karşı taraf defteri (ters işaret)"]], inf.b_perspective || "same") + '</select></label>' +
      '<label>Devir kayıtları<select id="qc-opening">' +
      opt([["exclude", "Devirleri hariç tut"], ["include", "Devirleri dahil et"], ["none", "Ayrım yok"]], inf.opening) + '</select></label>' +
      '<label>Sayı biçimi<select id="qc-numfmt">' +
      opt([["auto", "Otomatik (belirsizse uyar)"], ["tr", "Türkçe (1.234,56)"], ["en", "İngilizce (1,234.56)"]], "auto") + '</select></label>' +
      '<label>Tarih biçimi<select id="qc-datefmt">' +
      opt([["auto", "Otomatik (belirsizse uyar)"], ["dmy", "GG/AA/YYYY"], ["mdy", "AA/GG/YYYY"]], "auto") + '</select></label>' +
      '<label class="check"><input id="qc-example" type="checkbox"' + (state.mode === "Örnek veri" || !state.mode ? " checked" : "") + '> Kurgusal örnek veri</label>' +
      '</div>' +
      '<p class="muted" style="margin-top:8px"><strong>A:</strong> ' + esc(q.a.name) + ' (' + esc(q.a.row_count) + ' satır, ' + Object.keys(q.a.mapping).length + ' sütun) · ' +
      '<strong>B:</strong> ' + esc(q.b.name) + ' (' + esc(q.b.row_count) + ' satır, ' + Object.keys(q.b.mapping).length + ' sütun)</p>' +
      sampleHtml +
      '<div class="actions"><button type="button" id="quick-run-btn" class="primary">Onayla ve Mutabakatı Çalıştır</button>' +
      '<button type="button" id="quick-cancel-btn">Vazgeç</button></div>';

    $("quick-cancel-btn").onclick = invalidateConfirm;
    $("quick-run-btn").onclick = action(async () => {
      const elapsedMs = Math.max(100, Math.round(performance.now() - (quickStartTs || performance.now())));
      const inferred = {
        ...quickProfile.q.inferred,
        company: $("qc-company").value.trim(),
        group: $("qc-group").value,
        start: $("qc-start").value,
        end: $("qc-end").value,
        a_start: $("qc-start").value,
        a_end: $("qc-end").value,
        b_start: $("qc-start").value,
        b_end: $("qc-end").value,
        b_perspective: $("qc-persp").value,
        opening: $("qc-opening").value,
        number_format: $("qc-numfmt").value,
        date_format: $("qc-datefmt").value,
      };
      const res = await api("quick-run", {
        file_a: quickProfile.encA,
        file_b: quickProfile.encB,
        profile_a: quickProfile.q.a,
        profile_b: quickProfile.q.b,
        inferred,
        example: $("qc-example").checked,
        allow_partial: true,
        elapsed_ms: elapsedMs,
      });
      const sec = (elapsedMs / 1000).toFixed(1).replace(".", ",");
      $("first-value-badge").textContent = "Ölçülen akış süresi: " + sec + " sn (hedef ≤ 60 sn)";
      $("first-value-badge").hidden = false;
      quickStartTs = null;
      await refresh();
      $("run-choice").value = res.run.id;
      await loadRun(res.run.id);
      switchPage("results");
      alertUser("Mutabakat tamamlandı (" + sec + " sn).");
    });
  }

  // Enhance Results table with deterministic explanation (NO Assistant button!)
  window.paintControlRows = function () {
    if (!current) return;
    const query = $("control-query").value.trim().toLocaleLowerCase("tr"), status = $("control-result").value;
    const rows = current.results.filter(r => (!status || r.result === status) && (!query || (r.title + " " + r.token).toLocaleLowerCase("tr").includes(query)));
    const limit = Math.max(1, Math.ceil(rows.length / 25));
    resultPage = Math.min(limit, Math.max(1, resultPage));
    $("control-results-list").innerHTML = (rows.length ? table(
      ["Unvan ve cari", "Dönem", "A", "B", "Fark", "Para", "Sonuç ve olası neden", "Açıklanamayan", "Takip", ""],
      rows.slice((resultPage - 1) * 25, resultPage * 25).map(x => {
        const exp = x.explanation || {};
        const reasonCell = exp.primary_label
          ? '<strong>' + esc(x.result) + '</strong><br><small>' + esc(exp.primary_label) + '</small>'
          : '<strong>' + esc(x.result) + '</strong>';
        const unexp = exp.unexplained_amount ? '<span class="badge badge-overdue">' + esc(money(exp.unexplained_amount)) + '</span>' : "0,00";
        return [
          esc(x.title) + "<br><small>" + esc(x.token) + "</small>",
          esc(displayDate(x.period)), esc(money(x.a)), esc(money(x.b)), esc(money(x.delta)), esc(x.currency),
          reasonCell, unexp, esc(x.status || "—"),
          '<button data-detail="' + esc(x.id) + '">İncele</button>',
        ];
      })
    ) : empty("Bu kapsamda kontrol sonucu bulunamadı.")) +
      '<div class="actions"><button id="control-prev"' + (resultPage === 1 ? ' disabled' : '') + '>Önceki</button>' +
      '<span>' + resultPage + ' / ' + limit + ' · ' + rows.length + ' grup</span><button id="control-next"' + (resultPage === limit ? ' disabled' : '') + '>Sonraki</button></div>';
    $("control-prev").onclick = () => { resultPage -= 1; paintControlRows(); };
    $("control-next").onclick = () => { resultPage += 1; paintControlRows(); };
  };

  const origLoadRun = window.loadRun;
  window.loadRun = async function (id) {
    await origLoadRun(id);
    if (!current) {
      $("rollover-panel").hidden = true;
      $("unexplained-panel").hidden = true;
      return;
    }
    try {
      const ro = await api("rollover", { id: current.id });
      const rp = $("rollover-panel");
      if (ro.has_prior) {
        rp.hidden = false;
        const c = ro.counts;
        rp.innerHTML =
          '<h2>Ay Devri Karşılaştırması</h2>' +
          '<p class="muted">Güncel dönem: ' + esc(ro.current_period) + ' · Önceki dönem: ' + esc(ro.prior_period) + '</p>' +
          '<div class="kpi-strip">' +
          '<div class="kpi-card ok"><span>Kapanan bulgu</span><strong>' + c.closed + '</strong></div>' +
          '<div class="kpi-card info"><span>Kısmen azalan</span><strong>' + c.partial + '</strong></div>' +
          '<div class="kpi-card warn"><span>Hâlâ açık</span><strong>' + c.still_open + '</strong></div>' +
          '<div class="kpi-card bad"><span>Yeni çıkan</span><strong>' + c.new + '</strong></div></div>' +
          (ro.recurring_warnings?.length ? notice("Tekrarlayan dönem kayması/fark uyarısı: " + ro.recurring_warnings.map(w => w.title + " (" + w.token + ") · " + w.periods + " dönem").join("; "), true) : "");
      } else {
        rp.hidden = true;
      }

      const ux = await api("unexplained-report", { run: current.id });
      const up = $("unexplained-panel");
      up.hidden = false;
      up.innerHTML =
        '<h2>Açıklanamayan Fark Raporu</h2>' +
        '<p class="muted">' + esc(ux.advisory || config.unexplained_advisory || "") + '</p>' +
        (ux.rows?.length
          ? table(["Cari", "Unvan", "Dönem", "PB", "Açıklanamayan tutar", "Takip"],
              txt(ux.rows.map(r => [r.token, r.title, displayDate(r.period), r.currency, money(r.unexplained_amount), r.status || "—"])))
          : '<p class="notice">Bu çalıştırmada açık açıklanamayan fark yok.</p>');
    } catch (_) {}
  };

  document.addEventListener("DOMContentLoaded", () => {
    initQuickReconcile();
    if ($("download-unexplained-btn")) {
      $("download-unexplained-btn").onclick = action(async () => {
        if (!current) throw new Error("Önce bir çalıştırma seçin.");
        saveBlob(await api("unexplained-xlsx", { run: current.id }, true), "aciklanamayan-farklar.xlsx");
      });
    }
  });
})();
