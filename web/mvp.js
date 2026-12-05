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

  function setQuickStatus(msg) {
    const el = $("quick-status-line");
    if (!el) return;
    el.textContent = msg || "";
    el.hidden = !msg;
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
      if (!file) { alertUser("Yalnızca Excel (.xlsx) veya CSV (.csv) dosyası yükleyebilirsiniz.", true); return; }
      if (!quickStartTs) quickStartTs = performance.now();
      quickFiles[role] = file;
      paintQuickNames();
      invalidateConfirm();
      const label = role === "a" ? "Bizim kayıtlarımız" : "Karşı tarafın kayıtları";
      setQuickStatus(label + " seçildi: " + file.name + ".");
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
      setQuickStatus("Dosyalar yer değiştirildi: Bizim kayıtlarımız ↔ Karşı tarafın kayıtları.");
    };

    $("quick-inspect-btn").onclick = action(runQuickInspect);

    $("quick-demo-btn").onclick = action(async () => {
      setQuickStatus("Örnek dosyalar yükleniyor ve karşılaştırılıyor…");
      try {
        const res = await api("jury-demo/load", {});
        await refresh();
        $("run-choice").value = res.run.id;
        await loadRun(res.run.id);
        switchPage("results");
        alertUser("Örnek veriler yüklendi ve karşılaştırıldı (" + res.company + "). Şimdi sonuçları inceleyebilirsiniz.");
      } finally {
        setQuickStatus("");
      }
    });
  }

  async function runQuickInspect() {
    if (!quickFiles.a || !quickFiles.b) throw new Error("Lütfen hem 'Bizim kayıtlarımız' hem 'Karşı tarafın kayıtları' dosyasını seçin.");
    if (!quickStartTs) quickStartTs = performance.now();
    setQuickStatus("Dosyalar okunuyor ve sütunlar kontrol ediliyor…");
    let q, encA, encB;
    try {
      encA = await encode(quickFiles.a, 10);
      encB = await encode(quickFiles.b, 10);
      q = await api("quick-inspect", { file_a: encA, file_b: encB });
    } finally {
      setQuickStatus("");
    }
    quickProfile = { encA, encB, q };

    const inf = q.inferred;
    const missingHtml = (q.missing_confirmations || []).length
      ? notice("Kontrol etmeniz gereken bilgi: " + q.missing_confirmations.join(" · "), true) : "";
    const dupHtml = (q.a.duplicates?.length || q.b.duplicates?.length)
      ? notice("Not: Bu dosya daha önce de yüklenmişti. İsterseniz yeniden karşılaştırabilirsiniz.") : "";
    const sampleA = (q.a.sample_rows || []).slice(0, 3);
    const sampleHtml = sampleA.length
      ? '<details style="margin-top:8px"><summary>Örnek kayıt önizlemesi (' + esc(q.a.name) + ')</summary>' +
        table(["Satır", ...q.a.header], txt(sampleA.map(r => [r.number, ...q.a.header.map((_, i) => r.raw[i] || "")]))) + '</details>' : "";

    $("quick-confirm-card").hidden = false;
    $("quick-confirm-card").innerHTML =
      '<div class="notice">' +
      '<strong>Dosyalar alındı.</strong> Bizim kayıtlarımız: <strong>' + esc(q.a.row_count) + ' kayıt bulundu.</strong> · ' +
      'Karşı tarafın kayıtları: <strong>' + esc(q.b.row_count) + ' kayıt bulundu.</strong></div>' +
      '<h3>Bilgiler doğru mu?</h3>' +
      '<p class="muted">Şirket adını ve tarih aralığını kontrol edip karşılaştırmayı başlatın.</p>' +
      missingHtml + dupHtml +
      '<div class="grid">' +
      '<label>Şirket adı<input id="qc-company" value="' + esc(inf.company) + '" required placeholder="Şirket adını girin"></label>' +
      '<label>Firmaları nasıl eşleştirelim?<select id="qc-group">' + opt(Object.entries(config.groups), inf.group) + '</select></label>' +
      '<label>Başlangıç tarihi<input id="qc-start" type="date" value="' + esc(inf.start) + '" required></label>' +
      '<label>Bitiş tarihi<input id="qc-end" type="date" value="' + esc(inf.end) + '" required></label>' +
      '</div>' +
      '<details style="margin-top:10px"><summary>Ayrıntılar (dosya yönü, devreden bakiye, sayı/tarih biçimi)</summary>' +
      '<div class="grid" style="margin-top:10px">' +
      '<label>Karşı taraf dosyasının yönü<select id="qc-persp">' +
      opt([["same", "Aynı yönlü ikinci kayıt"], ["counterparty", "Karşı taraf ekstresi (borç/alacak ters)"]], inf.b_perspective || "same") + '</select></label>' +
      '<label>Önceki dönemden devreden bakiye<select id="qc-opening">' +
      opt([["exclude", "Devir satırlarını hariç tut"], ["include", "Devir satırlarını dahil et"], ["none", "Ayrım yapma"]], inf.opening) + '</select></label>' +
      '<label>Sayı biçimi<select id="qc-numfmt">' +
      opt([["auto", "Otomatik"], ["tr", "Türkçe (1.234,56)"], ["en", "İngilizce (1,234.56)"]], "auto") + '</select></label>' +
      '<label>Tarih biçimi<select id="qc-datefmt">' +
      opt([["auto", "Otomatik"], ["dmy", "GG/AA/YYYY"], ["mdy", "AA/GG/YYYY"]], "auto") + '</select></label>' +
      '<label class="check"><input id="qc-example" type="checkbox"' + (state.mode === "Örnek veri" || !state.mode ? " checked" : "") + '> Bu dosyalar deneme (örnek) verisidir</label>' +
      '</div></details>' +
      sampleHtml +
      '<div class="wizard-footer"><button type="button" id="quick-cancel-btn" class="btn-ghost">Vazgeç</button>' +
      '<button type="button" id="quick-run-btn" class="primary btn-lg">Dosyaları karşılaştır</button></div>';

    $("quick-cancel-btn").onclick = invalidateConfirm;
    $("quick-run-btn").onclick = action(async () => {
      setQuickStatus("Kayıtlar karşılaştırılıyor, farklar hesaplanıyor…");
      try {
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
        $("first-value-badge").textContent = "Karşılaştırma süresi: " + sec + " sn";
        $("first-value-badge").hidden = false;
        quickStartTs = null;
        await refresh();
        $("run-choice").value = res.run.id;
        await loadRun(res.run.id);
        switchPage("results");
        alertUser("Karşılaştırma tamamlandı (" + sec + " sn). Sonuçları aşağıda görebilirsiniz.");
      } finally {
        setQuickStatus("");
      }
    });
  }

  const MAIL_ELIGIBLE = new Set(["Eşleşti", "Tolerans içi", "Tutar farkı", "Yalnız A kaynağında", "Yalnız B kaynağında"]);
  let pickedRowId = "";

  function syncPrimaryMailBtn(rows) {
    const btn = $("results-primary-mail-btn");
    const helper = $("results-helper-text");
    if (!btn) return;
    const eligibleRows = (rows || []).filter(r => MAIL_ELIGIBLE.has(r.result));
    if (!eligibleRows.length) {
      pickedRowId = "";
      btn.disabled = true;
      if (helper) helper.textContent = "E-posta hazırlanabilecek uygun cari sonucu bulunamadı.";
      return;
    }
    if (!pickedRowId || !eligibleRows.some(r => r.id === pickedRowId)) {
      const firstDiff = eligibleRows.find(r => r.result !== "Eşleşti" && r.result !== "Tolerans içi");
      pickedRowId = (firstDiff || eligibleRows[0]).id;
    }
    const chosen = eligibleRows.find(r => r.id === pickedRowId) || eligibleRows[0];
    btn.disabled = false;
    btn.dataset.rowId = chosen.id;
    if (helper) helper.textContent = "Seçili cari: " + chosen.title + " (" + chosen.result + ")";
  }

  // Compact, non-overflowing Results table with single primary CTA ("İleri: E-postayı hazırla")
  window.paintControlRows = function () {
    if (!current) return;
    const query = $("control-query").value.trim().toLocaleLowerCase("tr"), status = $("control-result").value;
    const rows = current.results.filter(r => (!status || r.result === status) && (!query || (r.title + " " + r.token).toLocaleLowerCase("tr").includes(query)));
    syncPrimaryMailBtn(rows);
    const limit = Math.max(1, Math.ceil(rows.length / 25));
    resultPage = Math.min(limit, Math.max(1, resultPage));
    const slice = rows.slice((resultPage - 1) * 25, resultPage * 25);

    const bodyHtml = slice.map(x => {
      const exp = x.explanation || {};
      const eligible = MAIL_ELIGIBLE.has(x.result);
      const isSelected = x.id === pickedRowId;
      const isMatch = x.result === "Eşleşti" || x.result === "Tolerans içi";
      const isClosed = x.status === "Açıklandı veya kapatıldı";
      const isWaiting = x.status === "Karşı taraftan bilgi bekleniyor";
      let statusLabel = "İncelenmeli";
      let badgeCls = "badge-unclaimed";
      if (isMatch || isClosed) {
        statusLabel = "Doğrulandı";
        badgeCls = "badge-due";
      } else if (isWaiting) {
        statusLabel = "Bilgi bekleniyor";
        badgeCls = "badge-info";
      } else if (!eligible) {
        statusLabel = "İncelenmeli";
        badgeCls = "badge-overdue";
      }
      const detailLabel = (exp.primary_label && exp.primary_label !== x.result)
        ? x.result + " · " + exp.primary_label
        : x.result;
      return (
        '<tr data-select-row="' + esc(x.id) + '" class="' + (isSelected ? "result-row-selected" : "") + '">' +
        '<td><strong>' + esc(x.title) + '</strong><br><small class="muted">' + esc(x.token) + ' · ' + esc(displayDate(x.period)) + '</small></td>' +
        '<td class="num-col">' + esc(money(x.a)) + ' <small class="muted">' + esc(x.currency) + '</small></td>' +
        '<td class="num-col">' + esc(money(x.b)) + ' <small class="muted">' + esc(x.currency) + '</small></td>' +
        '<td class="num-col"><strong>' + esc(money(x.delta)) + '</strong> <small class="muted">' + esc(x.currency) + '</small></td>' +
        '<td><span class="badge ' + badgeCls + '">' + esc(statusLabel) + '</span><br><small class="muted">' + esc(detailLabel) + '</small></td>' +
        '<td class="act-col">' +
        (eligible ? '<button type="button" class="primary" data-wiz-start="' + esc(x.id) + '">Yanıtı hazırla</button> ' : "") +
        '<button type="button" class="btn-ghost" data-detail="' + esc(x.id) + '">Farkı incele</button>' +
        '</td></tr>'
      );
    }).join("");

    $("control-results-list").innerHTML = (slice.length
      ? '<div class="scroll"><table class="result-table"><thead><tr>' +
        '<th>Firma ve dönem</th><th class="num-col">Bizim kayıtlarımız</th><th class="num-col">Karşı tarafın kayıtları</th><th class="num-col">Fark</th><th>Durum</th><th class="act-col">İşlem</th>' +
        '</tr></thead><tbody>' + bodyHtml + '</tbody></table></div>'
      : empty("Aradığınız ölçüte uyan kayıt bulunamadı.")) +
      (limit > 1
        ? '<div class="actions"><button id="control-prev"' + (resultPage === 1 ? ' disabled' : '') + '>Önceki</button>' +
          '<span>' + resultPage + ' / ' + limit + ' · ' + rows.length + ' cari</span><button id="control-next"' + (resultPage === limit ? ' disabled' : '') + '>Sonraki</button></div>'
        : "");

    if ($("control-prev")) $("control-prev").onclick = () => { resultPage -= 1; paintControlRows(); };
    if ($("control-next")) $("control-next").onclick = () => { resultPage += 1; paintControlRows(); };

    $("control-results-list").querySelectorAll("tr[data-select-row]").forEach(tr => {
      tr.onclick = e => {
        if (e.target.closest("button")) return;
        const rid = tr.dataset.selectRow;
        if (!MAIL_ELIGIBLE.has((rows.find(r => r.id === rid) || {}).result)) return;
        pickedRowId = rid;
        paintControlRows();
      };
    });

    $("control-results-list").querySelectorAll("[data-wiz-start]").forEach(btn => {
      btn.onclick = action(async () => {
        pickedRowId = btn.dataset.wizStart;
        await window.startMailWizard(current.id, pickedRowId);
      });
    });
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
    if ($("results-primary-mail-btn")) {
      $("results-primary-mail-btn").onclick = action(async () => {
        if (!current) throw new Error("Önce bir kontrol sonucu yükleyin.");
        const rowId = $("results-primary-mail-btn").dataset.rowId || pickedRowId;
        if (!rowId) throw new Error("Lütfen listeden bir cari seçin.");
        await window.startMailWizard(current.id, rowId);
      });
    }
    if ($("download-unexplained-btn")) {
      $("download-unexplained-btn").onclick = action(async () => {
        if (!current) throw new Error("Önce bir çalıştırma seçin.");
        saveBlob(await api("unexplained-xlsx", { run: current.id }, true), "aciklanamayan-farklar.xlsx");
      });
    }
  });
})();
