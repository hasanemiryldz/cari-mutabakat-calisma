"use strict";
/* Phase 2 & Phase 2B UI: Collapsible Local Ollama Assistant, Streaming + Stop, Source Chips, Approval Cards, Constrained Report Studio */

(function () {
  let abortCtrl = null;
  let studioParsed = null;
  let activeTempSourceId = "";

  function setDrawerOpen(open) {
    const drawer = $("assistant-drawer");
    const shell = $("workspace-shell");
    if (!drawer || !shell) return;
    drawer.classList.toggle("collapsed", !open);
    shell.classList.toggle("asst-open", open);
  }

  function selectTab(tabName) {
    document.querySelectorAll("[data-asst-tab]").forEach(btn => {
      btn.setAttribute("aria-selected", btn.dataset.asstTab === tabName ? "true" : "false");
    });
    ["chat", "studio", "models"].forEach(name => {
      const el = $("asst-tab-" + name);
      if (el) el.hidden = name !== tabName;
    });
    if (tabName === "models") loadAssistantStatus(true);
    if (tabName === "studio") loadStudioRecipes();
  }

  async function loadAssistantStatus(renderModels = false) {
    try {
      const st = await api("assistant/status", {});
      const pill = $("asst-status-pill");
      if (pill) {
        const loc = st.is_local ? "yerel" : "UZAK!";
        const mdl = st.selected_model || "model seçilmedi";
        const stateTxt = st.available ? "çevrimiçi" : "çevrimdışı";
        pill.textContent = loc + " · " + mdl + " · " + stateTxt;
      }
      renderHistory(st.history || []);
      if (renderModels) renderModelsPanel(st);
    } catch (_) {}
  }

  function renderCitations(citations) {
    if (!citations || !citations.length) return "";
    return '<div style="margin-top:6px">' + citations.slice(0, 8).map(c =>
      '<button type="button" class="chip-btn" data-src-row="' + esc(c.source_id) + '" data-row-num="' + esc(c.row_number) + '">' + esc(c.label) + '</button>'
    ).join("") + '</div>';
  }

  function renderApprovalCards(cards) {
    if (!cards || !cards.length) return "";
    return cards.map(c =>
      '<div class="approval-box" data-card-id="' + esc(c.action_id) + '"><strong>' + esc(c.title) + '</strong>' +
      '<pre style="white-space:pre-wrap;margin:6px 0;font-family:inherit">' + esc((c.preview || []).join("\n")) + '</pre>' +
      '<div class="asst-form-actions"><button type="button" class="primary" data-approve-action="' + esc(c.action_id) + '" data-decision="approve">Onayla</button>' +
      '<button type="button" data-approve-action="' + esc(c.action_id) + '" data-decision="reject">Reddet</button></div></div>'
    ).join("");
  }

  function renderHistory(history) {
    const box = $("asst-messages");
    if (!box) return;
    if (!history.length) {
      box.innerHTML = '<p class="muted" style="font-size:.82rem">Sorularınızı yazın veya yukarıdaki örnek çiplerden birini seçin. Tüm sayılar deterministik araçlardan doğrulanır.</p>';
      return;
    }
    box.innerHTML = history.map(m => {
      const meta = m.meta || {};
      const badges = (meta.tags || []).map(t => '<span class="badge badge-overdue">' + esc(t) + '</span> ').join("");
      return '<div class="asst-msg ' + esc(m.role) + '">' + badges + esc(m.content) +
        renderCitations(meta.citations) + renderApprovalCards(meta.approval_cards) + '</div>';
    }).join("");
    box.scrollTop = box.scrollHeight;
  }

  async function sendChatMessage(text) {
    const msg = text.trim();
    if (!msg) return;
    const box = $("asst-messages");
    const uDiv = document.createElement("div");
    uDiv.className = "asst-msg user";
    uDiv.textContent = msg;
    box.appendChild(uDiv);

    const aDiv = document.createElement("div");
    aDiv.className = "asst-msg assistant";
    aDiv.textContent = "Düşünülüyor ve araçlar çalıştırılıyor…";
    box.appendChild(aDiv);
    box.scrollTop = box.scrollHeight;

    $("asst-send-btn").disabled = true;
    $("asst-stop-btn").hidden = false;
    abortCtrl = new AbortController();

    try {
      const resp = await fetch("/api/assistant/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Kontrol-Token": config.token },
        body: JSON.stringify({ message: msg, context: current ? { run_id: current.id } : {} }),
        signal: abortCtrl.signal,
      });
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({}));
        throw new Error(err.error || "Asistan yanıt veremedi.");
      }
      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let streamed = "";
      let finalPayload = null;

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const parts = buffer.split("\n\n");
        buffer = parts.pop() || "";
        for (const chunk of parts) {
          const lines = chunk.split("\n");
          let ev = "message", dataStr = "";
          for (const ln of lines) {
            if (ln.startsWith("event:")) ev = ln.slice(6).trim();
            else if (ln.startsWith("data:")) dataStr += ln.slice(5).trim();
          }
          if (!dataStr) continue;
          const payload = JSON.parse(dataStr);
          if (ev === "status") { aDiv.textContent = payload.text; }
          else if (ev === "token") { streamed += payload.delta; aDiv.textContent = streamed; box.scrollTop = box.scrollHeight; }
          else if (ev === "done") { finalPayload = payload; }
          else if (ev === "error") { throw new Error(payload.error || "Ollama hatası."); }
        }
      }
      if (finalPayload) {
        const badges = (finalPayload.tags || []).map(t => '<span class="badge badge-overdue">' + esc(t) + '</span> ').join("");
        aDiv.innerHTML = badges + esc(finalPayload.reply) + renderCitations(finalPayload.citations) + renderApprovalCards(finalPayload.approval_cards);
      }
    } catch (err) {
      if (err.name === "AbortError") {
        aDiv.textContent = (aDiv.textContent || "") + "\n[Durduruldu]";
      } else {
        aDiv.innerHTML = '<span class="badge badge-overdue">Hata</span> ' + esc(err.message);
      }
    } finally {
      $("asst-send-btn").disabled = false;
      $("asst-stop-btn").hidden = true;
      abortCtrl = null;
      box.scrollTop = box.scrollHeight;
    }
  }

  function renderModelsPanel(st) {
    const el = $("asst-models-panel");
    if (!el) return;
    const bench = st.benchmark;
    const rows = bench?.models || [];
    el.innerHTML =
      '<p><strong>Durum:</strong> ' + esc(st.available ? "Yerel Ollama erişilebilir" : (st.error || "Çevrimdışı")) + '</p>' +
      '<p><strong>Aktif model:</strong> ' + esc(st.selected_model || "—") + '</p>' +
      '<div class="asst-form-actions">' +
      '<button type="button" id="run-model-bench-btn" class="primary">Modelleri Test Et (25 Madde)</button>' +
      '<button type="button" id="dl-audit-xlsx-btn">Denetim Kaydı Excel</button></div>' +
      (rows.length
        ? '<div class="scroll" style="margin-top:10px">' + table(
            ["Model", "Skor", "Doğruluk", "Ort. ms", ""],
            rows.map(m => [
              esc(m.name), esc((m.score * 100).toFixed(1) + "%"),
              esc(m.passed + "/" + m.total), esc(m.avg_ms),
              '<button type="button" data-pick-model="' + esc(m.name) + '">' + (m.name === st.selected_model ? "Seçili" : "Seç") + '</button>',
            ])
          ) + '</div>'
        : '<p class="muted" style="margin-top:8px">Henüz model testi çalıştırılmadı. Yukarıdaki düğmeyle yüklü tool-destekli modelleri puanlayabilirsiniz.</p>');

    $("run-model-bench-btn").onclick = action(async () => {
      alertUser("Yerel modeller 25 maddelik Türkçe muhasebe testiyle puanlanıyor…");
      await api("assistant/benchmark", { force: true });
      await loadAssistantStatus(true);
      alertUser("Model puanlaması tamamlandı.");
    });
    $("dl-audit-xlsx-btn").onclick = action(async () => {
      saveBlob(await api("assistant/audit-xlsx", {}, true), "asistan-denetim-kaydi.xlsx");
    });
  }

  // Phase 2B: Constrained Report Studio
  async function loadStudioRecipes() {
    try {
      const res = await api("studio/recipes", {});
      const tList = $("studio-temp-list");
      if (tList) {
        tList.innerHTML = (res.temp_sources || []).map(t =>
          '<div class="approval-box"><strong>Geçici kaynak:</strong> ' + esc(t.name) + ' (' + esc(t.valid) + ' satır)' +
          '<div class="asst-form-actions" style="margin-top:5px">' +
          '<button type="button" data-use-temp="' + esc(t.id) + '">' + (activeTempSourceId === t.id ? "Seçili ✓" : "Kullan") + '</button>' +
          '<button type="button" data-save-temp="' + esc(t.id) + '">Kalıcı kaydet</button>' +
          '<button type="button" data-del-temp="' + esc(t.id) + '">Sil</button></div></div>'
        ).join("");
      }
      const rBox = $("studio-recipes-box");
      if (rBox) {
        rBox.innerHTML = res.recipes?.length
          ? '<strong>Kayıtlı Rapor Tarifleri</strong><div class="asst-chips" style="margin-top:5px">' +
            res.recipes.map(r => '<button type="button" data-run-recipe="' + esc(r.id) + '">' + esc(r.name) + '</button>').join("") + '</div>'
          : '';
        rBox._recipes = res.recipes || [];
      }
    } catch (_) {}
  }

  async function parseStudioPrompt() {
    const text = $("studio-prompt").value.trim();
    if (!text) throw new Error("Lütfen rapor kısıtlarını yazın.");
    studioParsed = await api("studio/parse", { text, source_id: activeTempSourceId || undefined });
    const card = $("studio-confirm-card");
    card.hidden = false;
    const funnelHtml = (studioParsed.row_funnel || []).length
      ? '<strong>Satır Hunisi</strong><ul class="funnel-list">' + studioParsed.row_funnel.map(s => '<li><span>' + esc(s.step) + '</span><strong>' + esc(s.count) + '</strong></li>').join("") + '</ul>'
      : '';
    const assumpHtml = (studioParsed.assumptions || []).length
      ? '<p class="muted" style="font-size:.8rem"><strong>Varsayımlar:</strong> ' + esc(studioParsed.assumptions.join(" · ")) + '</p>'
      : '';
    card.innerHTML =
      '<div class="confirm-card"><strong>Anladığım Kısıtlar (Onay Kartı)</strong><ul>' +
      studioParsed.human_summary.map(l => '<li>' + esc(l) + '</li>').join("") + '</ul>' +
      assumpHtml + funnelHtml +
      '<div class="asst-form-actions">' +
      '<button type="button" id="studio-approve-btn" class="primary">Onayla ve Raporla</button>' +
      '<button type="button" id="studio-cancel-btn">Vazgeç</button></div></div>';

    $("studio-cancel-btn").onclick = () => { card.hidden = true; studioParsed = null; };
    $("studio-approve-btn").onclick = action(async () => {
      const rep = await api("studio/build", { spec: studioParsed.spec });
      renderStudioResult(rep);
    });
  }

  function renderStudioResult(rep) {
    const el = $("studio-result-preview");
    el.innerHTML =
      '<div class="panel" style="margin-top:10px;padding:12px">' +
      '<strong>' + esc(rep.title) + '</strong><p class="muted" style="font-size:.82rem">' + esc(rep.draft_comment) + '</p>' +
      table(["Para", "Kayıt", "Net fark"], txt(rep.totals.map(t => [t.currency, t.count, money(t.delta_total)]))) +
      '<div class="asst-form-actions">' +
      '<button type="button" id="studio-dl-xlsx" class="primary">Excel İndir</button>' +
      '<button type="button" id="studio-save-recipe-btn">Tarif Olarak Kaydet</button></div></div>';

    $("studio-dl-xlsx").onclick = action(async () => {
      saveBlob(await api("studio/xlsx", { spec: rep.spec }, true), "kisitli-rapor.xlsx");
    });
    $("studio-save-recipe-btn").onclick = action(async () => {
      const name = prompt("Rapor tarifi adı:", rep.title + " (" + rep.period + ")");
      if (!name) return;
      await api("studio/recipe-save", { name, spec: rep.spec });
      await loadStudioRecipes();
      alertUser("Rapor tarifi kaydedildi.");
    });
  }

  // Expose helpers for Jury Demo & "Asistana sor"
  window.openAssistantWithPrompt = function (promptText) {
    setDrawerOpen(true);
    selectTab("chat");
    $("asst-input").value = promptText;
    sendChatMessage(promptText);
  };
  window.openStudioWithPrompt = function (promptText) {
    setDrawerOpen(true);
    selectTab("studio");
    $("studio-prompt").value = promptText;
    parseStudioPrompt().catch(e => alertUser(e.message, true));
  };

  function bootAssistant() {
    setDrawerOpen(false);
    $("toggle-assistant-btn").onclick = () => {
      const collapsed = $("assistant-drawer").classList.contains("collapsed");
      setDrawerOpen(collapsed);
    };
    $("asst-collapse-btn").onclick = () => setDrawerOpen(false);
    document.querySelectorAll("[data-asst-tab]").forEach(btn => {
      btn.onclick = () => selectTab(btn.dataset.asstTab);
    });
    $("asst-form").onsubmit = e => {
      e.preventDefault();
      const val = $("asst-input").value;
      $("asst-input").value = "";
      sendChatMessage(val);
    };
    $("asst-stop-btn").onclick = () => { if (abortCtrl) abortCtrl.abort(); };
    $("asst-clear-btn").onclick = action(async () => {
      await api("assistant/clear", {});
      renderHistory([]);
    });
    $("studio-parse-btn").onclick = action(parseStudioPrompt);
    $("studio-file").onchange = action(async () => {
      const f = $("studio-file").files[0];
      if (!f) return;
      const enc = await encode(f, 10);
      const up = await api("studio/upload-temp", enc);
      activeTempSourceId = up.id;
      await loadStudioRecipes();
      alertUser("Geçici kaynak yüklendi: " + up.name + " (" + up.valid + " satır).");
    });

    // Delegated click handler: ONLY intercept assistant/studio buttons (never preventDefault on other clicks!)
    document.addEventListener("click", async e => {
      const qChip = e.target.closest("[data-asst-q]");
      const sChip = e.target.closest("[data-studio-q]");
      const askBtn = e.target.closest("[data-ask-asst]");
      const appBtn = e.target.closest("[data-approve-action]");
      const pickM = e.target.closest("[data-pick-model]");
      const useT = e.target.closest("[data-use-temp]");
      const saveT = e.target.closest("[data-save-temp]");
      const delT = e.target.closest("[data-del-temp]");
      const runRec = e.target.closest("[data-run-recipe]");
      if (!qChip && !sChip && !askBtn && !appBtn && !pickM && !useT && !saveT && !delT && !runRec) return;
      e.preventDefault();
      try {
        if (qChip) { sendChatMessage(qChip.dataset.asstQ); return; }
        if (sChip) { $("studio-prompt").value = sChip.dataset.studioQ; await parseStudioPrompt(); return; }
        if (askBtn) {
          window.openAssistantWithPrompt(askBtn.dataset.askAsst + " (" + askBtn.dataset.askTitle + ") carisinin fark nedenini kanıtlı açıkla.");
          return;
        }
        if (appBtn) {
          const res = await api("assistant/approve", { action_id: appBtn.dataset.approveAction, decision: appBtn.dataset.decision });
          const box = appBtn.closest(".approval-box");
          if (box) box.innerHTML = '<strong>' + (res.status === "approved" ? "Onaylandı ve uygulandı ✓" : "Reddedildi") + '</strong>';
          await refresh();
          return;
        }
        if (pickM) {
          await api("assistant/model", { model: pickM.dataset.pickModel });
          await loadAssistantStatus(true);
          return;
        }
        if (useT) { activeTempSourceId = activeTempSourceId === useT.dataset.useTemp ? "" : useT.dataset.useTemp; await loadStudioRecipes(); return; }
        if (saveT) { await api("studio/save-temp", { id: saveT.dataset.saveTemp, example: true }); await refresh(); alertUser("Kalıcı çalışma alanına kaydedildi."); return; }
        if (delT) { await api("studio/delete-temp", { id: delT.dataset.delTemp }); if (activeTempSourceId === delT.dataset.delTemp) activeTempSourceId = ""; await loadStudioRecipes(); return; }
        if (runRec) {
          const rec = ($("studio-recipes-box")._recipes || []).find(r => r.id === runRec.dataset.runRecipe);
          if (rec) { const rep = await api("studio/build", { spec: rec.spec }); renderStudioResult(rep); }
        }
      } catch (err) {
        alertUser(err.message, true);
      }
    });

    const waitCfg = setInterval(() => {
      if (typeof config !== "undefined" && config) {
        clearInterval(waitCfg);
        loadAssistantStatus(false);
      }
    }, 150);
  }
  if (document.readyState === "loading") window.addEventListener("DOMContentLoaded", bootAssistant);
  else bootAssistant();
})();
