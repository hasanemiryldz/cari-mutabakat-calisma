"use strict";
/* 4 Adımlı Mutabakat E-posta Sihirbazı (Sonuçlar → E-posta → Alıcı → Gönder),
   E-posta Takibi ve Ayarlar bölümleri. */

(function () {
  pages.mail = [
    "E-posta Hazırla",
    "Adım adım ilerleyerek mutabakat e-postasını gözden geçirin ve gönderin."
  ];

  let mailData = null;
  const mailKinds = { match: "Mutabıkız", diff: "Fark var" };
  const mailTone = { Taslak: "", Engellendi: " error", Hata: " error", Gönderiliyor: " error" };
  const mailTime = v => (v ? String(v).replace("T", " ").slice(0, 16) : "—");

  function mActor() { return localStorage.getItem("muhasebe_actor") || "kullanici"; }
  function mRole() { return localStorage.getItem("muhasebe_role") || "hazirlayan"; }

  const mIn = (label, name, val = "", type = "text", req = false, placeholder = "") =>
    '<label>' + esc(label) + '<input type="' + esc(type) + '" name="' + esc(name) + '" value="' + esc(val ?? "") + '"' +
    (placeholder ? ' placeholder="' + esc(placeholder) + '"' : "") + (req ? " required" : "") + '></label>';
  const mSel = (label, name, items, cur = "") =>
    '<label>' + esc(label) + '<select name="' + esc(name) + '">' + opt(items, cur) + '</select></label>';
  const mArea = (label, name, val = "", rows = 5) =>
    '<label>' + esc(label) + '<textarea name="' + esc(name) + '" rows="' + rows + '">' + esc(val ?? "") + '</textarea></label>';
  const mChk = (label, name, checked = false) =>
    '<label class="check"><input type="checkbox" name="' + esc(name) + '"' + (checked ? " checked" : "") + '> ' + esc(label) + '</label>';

  // --- Wizard State (preserved across Back / Forward) ---
  const wiz = {
    step: 2,          // 2 = E-posta, 3 = Alıcı, 4 = Gönder, "result" = Sonuç
    runId: "",
    rowId: "",
    meta: null,       // response from /api/mail-preview
    subject: "",
    body: "",
    selectedTo: [],
    testTo: "",
    draftId: "",
    approvedBy: "",
    preparedBy: "",
    sendResult: null, // { ok, test, to, error, guidance }
  };

  function stepperHtml(activeStep) {
    const items = [
      [1, "Sonuçlar"],
      [2, "E-posta"],
      [3, "Alıcı"],
      [4, "Gönder"],
    ];
    const numActive = activeStep === "result" ? 5 : activeStep;
    return '<ol class="wizard-stepper" aria-label="İlerleme adımları">' + items.map(([num, label]) => {
      const cls = num === numActive ? "step-active" : num < numActive ? "step-done" : "";
      const clickable = num < numActive && activeStep !== "result" ? ' data-wiz-jump="' + num + '" tabindex="0"' : "";
      return '<li class="' + cls + '"' + clickable + '><span>' + (num < numActive ? "✓" : num) + '</span><strong>' + esc(label) + '</strong></li>';
    }).join("") + '</ol>';
  }

  function contextStripHtml(meta) {
    const badgeCls = meta.kind === "match" ? "badge-due" : "badge-unclaimed";
    return (
      '<div class="wizard-context">' +
      '<div><span>Cari</span><strong>' + esc(meta.title) + '</strong></div>' +
      '<div><span>Dönem</span><strong>' + esc(displayDate(meta.period)) + '</strong></div>' +
      '<div><span>Bizim kayıtlarımız</span><strong>' + esc(money(meta.ours)) + ' ' + esc(meta.currency) + '</strong></div>' +
      '<div><span>Karşı tarafın kayıtları</span><strong>' + esc(money(meta.theirs)) + ' ' + esc(meta.currency) + '</strong></div>' +
      '<div><span>Fark</span><strong>' + esc(money(meta.delta)) + ' ' + esc(meta.currency) + '</strong></div>' +
      '<div><span>Sonuç</span><span class="badge ' + badgeCls + '">' + esc(meta.result) + '</span></div>' +
      '</div>'
    );
  }

  function errorGuidance(errText) {
    const msg = String(errText || "");
    const low = msg.toLocaleLowerCase("tr");
    if (low.includes("şifre") || low.includes("password") || low.includes("auth")) {
      return "Ayarlar > E-posta Gönderim bölümünden SMTP şifrenizi girin ve tekrar deneyin.";
    }
    if (low.includes("sunucu") || low.includes("bağlan") || low.includes("connection") || low.includes("timed out")) {
      return "Ayarlar > E-posta Gönderim bölümünden SMTP sunucu adresi, port ve güvenlik ayarını kontrol edin.";
    }
    if (low.includes("test alıcısı") || low.includes("test")) {
      return "Test modu açık olduğu için kendi test e-posta adresinizi girmeniz gerekiyor. Alıcı adımına dönüp tamamlayabilirsiniz.";
    }
    if (low.includes("çift göz") || low.includes("onaylanmadı")) {
      return "Çift kişi onayı etkin. Farklı bir onaylayan adıyla taslağı onayladıktan sonra gönderimi tekrar deneyin.";
    }
    if (low.includes("550") || low.includes("alıcı") || low.includes("mailbox") || low.includes("onaylı")) {
      return "Alıcı adımına dönerek e-posta adresinin doğruluğunu kontrol edin.";
    }
    return "Geri dönüp bilgileri kontrol edin veya Ayarlar bölümünden e-posta bağlantınızı test edin.";
  }

  async function ensureDraftSynced() {
    const prep = await api("mail-prepare", {
      run: wiz.runId,
      ids: [wiz.rowId],
      actor: mActor(),
      role: mRole(),
    });
    const refreshed = await api("mail-preview", { run: wiz.runId, id: wiz.rowId });
    wiz.meta = refreshed;
    const draftId = (prep.draft_ids && prep.draft_ids[0]) || (refreshed.existing_draft && refreshed.existing_draft.id) || wiz.draftId;
    if (!draftId) {
      throw new Error("Taslak oluşturulamadı. Bu cari için onaylı e-posta adresi tanımlı olduğundan emin olun.");
    }
    wiz.draftId = draftId;
    const editPayload = {
      id: draftId,
      action: "edit",
      subject: wiz.subject,
      body: wiz.body,
      actor: mActor(),
      role: mRole(),
    };
    if (wiz.selectedTo.length) {
      editPayload.to = wiz.selectedTo;
    }
    await api("mail-item", editPayload);
    const after = await api("mail-preview", { run: wiz.runId, id: wiz.rowId });
    wiz.meta = after;
    wiz.preparedBy = after.existing_draft?.prepared_by || mActor();
    wiz.approvedBy = after.existing_draft?.approved_by || "";
    return draftId;
  }

  async function copyWizardText(btnEl) {
    const subj = ($("wiz-subject")?.value ?? wiz.subject ?? "").trim();
    const body = ($("wiz-body")?.value ?? wiz.body ?? "").trim();
    const full = "Konu: " + subj + "\n\n" + body;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(full);
    } else {
      const ta = document.createElement("textarea");
      ta.value = full;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
    }
    if (btnEl) {
      const orig = btnEl.textContent;
      btnEl.textContent = "Kopyalandı ✓";
      setTimeout(() => { btnEl.textContent = orig; }, 2200);
    }
    alertUser("Konu ve e-posta metni panoya kopyalandı. İstediğiniz e-posta uygulamasına yapıştırabilirsiniz.");
  }

  function renderStep2() {
    const m = wiz.meta;
    const editedNote = (wiz.subject !== m.subject || wiz.body !== m.body)
      ? '<button type="button" id="wiz-reset-text" class="btn-ghost" style="font-size:.82rem;padding:4px 10px">Otomatik taslağa dön</button>'
      : "";
    return (
      stepperHtml(2) +
      '<div class="wizard-card">' +
      '<div class="daily-top"><div><h2 class="wizard-question">E-posta metni uygun mu?</h2>' +
      '<p class="wizard-sub">Cari adı, dönem ve tutarlar otomatik dolduruldu. Dilerseniz düzenleyip hemen kopyalayabilirsiniz.</p></div>' +
      editedNote + '</div>' +
      contextStripHtml(m) +
      '<label style="margin-bottom:14px">Konu<input type="text" id="wiz-subject" value="' + esc(wiz.subject) + '" required></label>' +
      '<label>Mesaj<textarea id="wiz-body" rows="12">' + esc(wiz.body) + '</textarea></label>' +
      '<div class="wizard-footer">' +
      '<button type="button" id="wiz-back-1" class="btn-ghost">← Geri: Sonuçlar</button>' +
      '<div class="actions" style="margin:0">' +
      '<button type="button" id="wiz-copy-btn" class="primary btn-lg">Konu ve metni kopyala</button>' +
      '<button type="button" id="wiz-next-3" class="btn-ghost">İleri →</button>' +
      '</div></div></div>'
    );
  }

  function renderStep3() {
    const m = wiz.meta;
    const approvedContacts = (m.contacts || []).filter(c => c.approved !== false);
    const hasApproved = approvedContacts.length > 0;
    const selectedSet = new Set(wiz.selectedTo.map(e => e.toLowerCase()));

    let recipientBlock = "";
    if (hasApproved) {
      const cards = approvedContacts.map((c, idx) => {
        const checked = selectedSet.has(c.email.toLowerCase());
        const metaTxt = [c.person, c.role].filter(Boolean).join(" · ") || "Onaylı yetkili";
        return (
          '<label class="recipient-card' + (checked ? " selected" : "") + '">' +
          '<input type="checkbox" data-wiz-rcpt="' + esc(c.email) + '" id="wiz-rcpt-' + idx + '"' + (checked ? " checked" : "") + '>' +
          '<div class="rc-info"><span class="rc-email">' + esc(c.email) + '</span>' +
          '<span class="rc-meta">' + esc(metaTxt) + '</span></div></label>'
        );
      }).join("");
      recipientBlock =
        '<p class="muted" style="margin:0 0 8px">' +
        (approvedContacts.length > 1
          ? "Bu cari için birden fazla onaylı yetkili kayıtlı. Göndermek istediklerinizi seçin:"
          : "Kayıtlı onaylı e-posta adresi otomatik getirildi:") +
        '</p>' +
        '<div class="recipient-list">' + cards + '</div>' +
        '<details style="margin-top:12px"><summary>+ Başka bir onaylı adres ekle</summary>' +
        '<div class="grid" style="margin-top:10px">' +
        '<label>Yeni e-posta adresi<input type="email" id="wiz-add-email" placeholder="ornek@firma.com"></label>' +
        '<label>Yetkili adı (isteğe bağlı)<input type="text" id="wiz-add-person" placeholder="Örn. Ayşe Yılmaz"></label>' +
        '</div><div class="actions"><button type="button" id="wiz-add-contact-btn">Onaylı olarak ekle</button></div></details>';
    } else {
      recipientBlock =
        '<div class="setup-banner"><strong>Bu cari için kayıtlı onaylı e-posta adresi yok.</strong>' +
        'Göndermek istediğiniz yetkili adresini aşağıya yazın; rehbere onaylı olarak kaydedip devam edelim.</div>' +
        '<div class="grid">' +
        '<label>Onaylı e-posta adresi<input type="email" id="wiz-new-email" placeholder="muhasebe@firma.com" required></label>' +
        '<label>Yetkili adı (isteğe bağlı)<input type="text" id="wiz-new-person" placeholder="Örn. Mehmet Kaya"></label>' +
        '</div>';
    }

    let testBlock = "";
    if (m.test_mode) {
      if (wiz.testTo) {
        testBlock =
          '<div class="test-banner"><div><strong>Test modu açık:</strong> Bu e-posta gerçek alıcıya değil, ' +
          'yalnızca <strong>' + esc(wiz.testTo) + '</strong> adresine <code>[TEST]</code> etiketiyle gönderilecek.</div></div>';
      } else {
        testBlock =
          '<div class="setup-banner"><strong>Test modu açık ancak test adresi girilmemiş.</strong>' +
          'Gönderimden önce deneme e-postasının geleceği kendi adresinizi yazın:' +
          '<label style="margin-top:8px">Test e-posta adresiniz<input type="email" id="wiz-test-to" placeholder="adiniz@sirketiniz.com" required></label></div>';
      }
    }

    return (
      stepperHtml(3) +
      '<div class="wizard-card">' +
      '<h2 class="wizard-question">Bu e-posta kime gönderilsin?</h2>' +
      '<p class="wizard-sub"><strong>' + esc(m.title) + '</strong> için onaylı alıcı adresini kontrol edin.</p>' +
      recipientBlock +
      testBlock +
      '<div class="wizard-footer">' +
      '<button type="button" id="wiz-back-2" class="btn-ghost">← Geri: E-posta</button>' +
      '<button type="button" id="wiz-next-4" class="primary btn-lg">İleri →</button>' +
      '</div></div>'
    );
  }

  function renderStep4() {
    const m = wiz.meta;
    const realTo = wiz.selectedTo.join(", ") || "—";
    const attText = (m.attachments && m.attachments.length) ? m.attachments.join(", ") : "Ek yok";

    const testBanner = m.test_mode
      ? '<div class="test-banner"><div><strong>Test Modu Etkin:</strong> E-posta gerçek alıcıya gitmez; yalnızca ' +
        '<strong>' + esc(wiz.testTo || m.test_to) + '</strong> adresine <code>[TEST]</code> ön ekiyle gönderilir.</div></div>'
      : '<div class="notice error"><strong>Canlı Gönderim:</strong> Test modu kapalı. E-posta doğrudan karşı tarafın adresine gönderilecektir.</div>';

    let smtpBlock = "";
    if (!m.smtp_ready && (m.smtp_missing || []).length) {
      const missing = m.smtp_missing;
      smtpBlock =
        '<details style="margin-top:14px"><summary>Uygulamadan doğrudan göndermek isterseniz (SMTP kurulumu — isteğe bağlı)</summary>' +
        '<div class="setup-banner" style="margin-top:10px"><strong>Eksik bilgiler:</strong> ' + esc(missing.join(", ")) +
        '<div class="grid" style="margin-top:10px">' +
        (missing.includes("SMTP sunucusu") ? '<label>E-posta sunucusu (SMTP)<input id="wiz-smtp-host" placeholder="smtp.sirketiniz.com"></label>' : "") +
        (missing.includes("Gönderen e-posta adresi") ? '<label>Gönderen adresiniz<input id="wiz-smtp-from" type="email" placeholder="muhasebe@sirketiniz.com"></label>' : "") +
        (missing.includes("SMTP şifresi") ? '<label>E-posta şifresi (yalnız bu oturumda)<input id="wiz-smtp-pass" type="password" autocomplete="new-password"></label>' : "") +
        '</div><div class="actions">' +
        '<button type="button" id="wiz-save-smtp-btn">Bilgileri kaydet</button>' +
        '<button type="button" data-go="settings" class="btn-ghost">Tüm Ayarları aç</button>' +
        '</div></div></details>';
    }

    let approverBlock = "";
    if (m.require_approver && m.smtp_ready) {
      if (wiz.approvedBy) {
        approverBlock = '<div class="notice"><strong>Çift kişi onayı tamamlandı:</strong> Onaylayan: ' + esc(wiz.approvedBy) + '</div>';
      } else {
        approverBlock =
          '<div class="setup-banner"><strong>Çift kişi onayı gerekiyor:</strong> Hazırlayan (' + esc(wiz.preparedBy || mActor()) + ') dışında bir yetkili onaylamalıdır.' +
          '<div class="grid" style="margin-top:8px">' +
          '<label>Onaylayan kişi adı<input id="wiz-approver-name" placeholder="Örn. Finans Müdürü"></label>' +
          '</div><div class="actions"><button type="button" id="wiz-approve-btn">Taslağı onayla</button></div></div>';
      }
    }

    const canSend = m.smtp_ready && (!m.require_approver || !!wiz.approvedBy);

    return (
      stepperHtml(4) +
      '<div class="wizard-card">' +
      '<h2 class="wizard-question">E-postayı göndermek istiyor musunuz?</h2>' +
      '<p class="wizard-sub">Metni tek tıkla kopyalayıp kendi e-posta uygulamanızdan gönderebilirsiniz.</p>' +
      (m.smtp_ready ? testBanner : "") +
      '<div class="summary-box">' +
      '<div class="summary-row"><span>Alıcı</span><div><strong>' + esc(realTo) + '</strong>' +
      (m.smtp_ready && m.test_mode ? '<br><small class="muted">Test modunda teslim adresi: ' + esc(wiz.testTo || m.test_to) + '</small>' : "") + '</div></div>' +
      '<div class="summary-row"><span>Konu</span><div><strong>' + esc((m.smtp_ready && m.test_mode ? "[TEST] " : "") + wiz.subject) + '</strong></div></div>' +
      '<div class="summary-row"><span>Ekler</span><div>' + esc(attText) + '</div></div>' +
      '<div class="summary-row"><span>Mesaj</span><pre class="summary-body">' + esc(wiz.body) + '</pre></div>' +
      '</div>' +
      approverBlock +
      smtpBlock +
      '<div class="wizard-footer">' +
      '<button type="button" id="wiz-back-3" class="btn-ghost">← Geri: Alıcı</button>' +
      '<div class="actions" style="margin:0">' +
      '<button type="button" id="wiz-copy-btn" class="' + (canSend ? "btn-ghost" : "primary btn-lg") + '">Konu ve metni kopyala</button>' +
      (canSend ? '<button type="button" id="wiz-send-btn" class="primary btn-lg">E-postayı gönder</button>' : '<button type="button" id="wiz-send-btn" class="btn-ghost" disabled title="Doğrudan gönderim için SMTP kurulumu gerekir">E-postayı gönder</button>') +
      '</div></div></div>'
    );
  }

  function renderResultStep() {
    const r = wiz.sendResult || {};
    if (r.ok) {
      return (
        stepperHtml("result") +
        '<div class="wizard-card">' +
        '<div class="result-status-box">' +
        '<h3>' + (r.test ? "Test e-postası başarıyla gönderildi" : "E-posta başarıyla gönderildi") + '</h3>' +
        '<p style="margin:6px 0 0">' +
        (r.test
          ? 'E-posta yalnızca test adresinize (<strong>' + esc(r.to) + '</strong>) iletildi. Gerçek alıcıya gönderim yapılmadı.'
          : 'Mutabakat e-postası <strong>' + esc(r.to) + '</strong> adresine iletildi ve E-posta Takibi listesine kaydedildi.') +
        '</p></div>' +
        '<div class="wizard-footer">' +
        '<button type="button" data-go="followup" class="btn-ghost">E-posta Takibini aç</button>' +
        '<button type="button" data-go="results" class="primary btn-lg">Sonuçlara dön</button>' +
        '</div></div>'
      );
    }
    return (
      stepperHtml("result") +
      '<div class="wizard-card">' +
      '<div class="result-status-box is-error">' +
      '<h3>E-posta gönderilemedi</h3>' +
      '<p style="margin:6px 0"><strong>Neden:</strong> ' + esc(r.error || "Bilinmeyen bir hata oluştu.") + '</p>' +
      '<p style="margin:6px 0 0"><strong>Ne yapmalısınız?</strong> ' + esc(r.guidance || errorGuidance(r.error)) + '</p>' +
      '</div>' +
      '<div class="wizard-footer">' +
      '<button type="button" data-go="settings" class="btn-ghost">Ayarları aç</button>' +
      '<button type="button" id="wiz-retry-back" class="primary btn-lg">← Geri dön ve düzelt</button>' +
      '</div></div>'
    );
  }

  function renderWizard() {
    const host = $("mail");
    if (!host) return;
    if (!wiz.meta) {
      host.innerHTML =
        stepperHtml(2) +
        '<div class="wizard-card">' +
        '<h2 class="wizard-question">Önce bir cari seçin</h2>' +
        '<p class="wizard-sub">Sonuçlar ekranından bir cari seçip "İleri: E-postayı hazırla" butonuna basın.</p>' +
        '<div class="wizard-footer"><button type="button" data-go="results" class="primary btn-lg">Sonuçlara git</button></div></div>';
      return;
    }

    if (wiz.step === 2) host.innerHTML = renderStep2();
    else if (wiz.step === 3) host.innerHTML = renderStep3();
    else if (wiz.step === 4) host.innerHTML = renderStep4();
    else host.innerHTML = renderResultStep();

    bindWizardEvents();
  }

  function bindWizardEvents() {
    // Stepper back-jumps
    document.querySelectorAll("[data-wiz-jump]").forEach(el => {
      el.onclick = () => {
        const target = +el.dataset.wizJump;
        if (wiz.step === 2) {
          if ($("wiz-subject")) wiz.subject = $("wiz-subject").value;
          if ($("wiz-body")) wiz.body = $("wiz-body").value;
        }
        if (target === 1) { switchPage("results"); return; }
        wiz.step = target;
        renderWizard();
      };
    });

    // Copy text button (Step 2 & Step 4)
    if ($("wiz-copy-btn")) {
      $("wiz-copy-btn").onclick = action(async () => {
        await copyWizardText($("wiz-copy-btn"));
      });
    }

    // Step 2 bindings
    if ($("wiz-subject")) {
      $("wiz-subject").oninput = e => { wiz.subject = e.target.value; };
    }
    if ($("wiz-body")) {
      $("wiz-body").oninput = e => { wiz.body = e.target.value; };
    }
    if ($("wiz-reset-text")) {
      $("wiz-reset-text").onclick = () => {
        wiz.subject = wiz.meta.subject;
        wiz.body = wiz.meta.body;
        renderWizard();
      };
    }
    if ($("wiz-back-1")) {
      $("wiz-back-1").onclick = () => switchPage("results");
    }
    if ($("wiz-next-3")) {
      $("wiz-next-3").onclick = action(async () => {
        const subj = ($("wiz-subject")?.value || "").trim();
        const body = ($("wiz-body")?.value || "").trim();
        if (!subj || !body) throw new Error("Konu ve mesaj boş bırakılamaz.");
        wiz.subject = subj;
        wiz.body = body;
        wiz.step = 3;
        renderWizard();
      });
    }

    // Step 3 bindings
    document.querySelectorAll("[data-wiz-rcpt]").forEach(chk => {
      chk.onchange = () => {
        const chosen = [...document.querySelectorAll("[data-wiz-rcpt]:checked")].map(c => c.dataset.wizRcpt);
        wiz.selectedTo = chosen;
        chk.closest(".recipient-card")?.classList.toggle("selected", chk.checked);
      };
    });
    if ($("wiz-add-contact-btn")) {
      $("wiz-add-contact-btn").onclick = action(async () => {
        const emailVal = ($("wiz-add-email")?.value || "").trim();
        const personVal = ($("wiz-add-person")?.value || "").trim();
        if (!emailVal) throw new Error("Lütfen geçerli bir e-posta adresi girin.");
        await api("mail-contact", {
          company: wiz.meta.company,
          name: wiz.meta.token,
          contacts_list: [{ person: personVal, role: "", email: emailVal, approved: true }],
          append: true,
          actor: mActor(),
        });
        const refreshed = await api("mail-preview", { run: wiz.runId, id: wiz.rowId });
        wiz.meta = refreshed;
        if (!wiz.selectedTo.some(e => e.toLowerCase() === emailVal.toLowerCase())) {
          wiz.selectedTo.push(emailVal);
        }
        renderWizard();
        alertUser("Yeni onaylı adres eklendi.");
      });
    }
    if ($("wiz-back-2")) {
      $("wiz-back-2").onclick = () => {
        wiz.step = 2;
        renderWizard();
      };
    }
    if ($("wiz-next-4")) {
      $("wiz-next-4").onclick = action(async () => {
        // If no approved contact existed yet, save the inline email first
        if ($("wiz-new-email")) {
          const emailVal = $("wiz-new-email").value.trim();
          const personVal = ($("wiz-new-person")?.value || "").trim();
          if (!emailVal) throw new Error("Devam etmek için onaylı bir e-posta adresi girin.");
          await api("mail-contact", {
            company: wiz.meta.company,
            name: wiz.meta.token,
            contacts_list: [{ person: personVal, role: "", email: emailVal, approved: true }],
            actor: mActor(),
          });
          wiz.selectedTo = [emailVal];
        } else {
          const chosen = [...document.querySelectorAll("[data-wiz-rcpt]:checked")].map(c => c.dataset.wizRcpt);
          if (!chosen.length) throw new Error("En az bir alıcı seçmelisiniz.");
          wiz.selectedTo = chosen;
        }

        // If Test Mode is ON and test_to was missing, save it now
        if ($("wiz-test-to")) {
          const testVal = $("wiz-test-to").value.trim();
          if (!testVal) throw new Error("Test modu açıkken kendi test e-posta adresinizi girmeniz gerekir.");
          await api("mail-settings", { test_to: testVal, test_mode: true });
          wiz.testTo = testVal;
        }

        // Refresh preview state & sync draft if require_approver is enabled
        const refreshed = await api("mail-preview", { run: wiz.runId, id: wiz.rowId });
        wiz.meta = refreshed;
        if (refreshed.test_to) wiz.testTo = refreshed.test_to;
        if (refreshed.require_approver) {
          await ensureDraftSynced();
        }
        wiz.step = 4;
        renderWizard();
      });
    }

    // Step 4 bindings
    if ($("wiz-back-3")) {
      $("wiz-back-3").onclick = () => {
        wiz.step = 3;
        renderWizard();
      };
    }
    if ($("wiz-save-smtp-btn")) {
      $("wiz-save-smtp-btn").onclick = action(async () => {
        const payload = {};
        if ($("wiz-smtp-host")) payload.host = $("wiz-smtp-host").value.trim();
        if ($("wiz-smtp-from")) payload.from_email = $("wiz-smtp-from").value.trim();
        if ($("wiz-smtp-pass")) payload.password = $("wiz-smtp-pass").value;
        await api("mail-settings", payload);
        wiz.meta = await api("mail-preview", { run: wiz.runId, id: wiz.rowId });
        renderWizard();
        alertUser("Eksik gönderim bilgileri kaydedildi.");
      });
    }
    if ($("wiz-approve-btn")) {
      $("wiz-approve-btn").onclick = action(async () => {
        const approver = ($("wiz-approver-name")?.value || "").trim();
        if (!approver) throw new Error("Lütfen onaylayan kişinin adını girin.");
        const draftId = await ensureDraftSynced();
        await api("mail-item", { id: draftId, action: "approve", actor: approver, role: "onaylayan" });
        wiz.approvedBy = approver;
        renderWizard();
        alertUser("Taslak " + approver + " tarafından onaylandı.");
      });
    }
    if ($("wiz-send-btn")) {
      $("wiz-send-btn").onclick = action(async () => {
        try {
          const draftId = wiz.meta.require_approver && wiz.approvedBy && wiz.draftId
            ? wiz.draftId
            : await ensureDraftSynced();
          const res = await api("mail-send", {
            ids: [draftId],
            actor: mActor(),
            role: mRole(),
          });
          if (res.sent > 0) {
            wiz.sendResult = {
              ok: true,
              test: !!res.test,
              to: res.test ? (wiz.testTo || wiz.meta.test_to) : wiz.selectedTo.join(", "),
            };
          } else {
            const st = await api("mail-state", {});
            const item = (st.outbox || []).find(i => i.id === draftId);
            const reason = item?.reason || "E-posta sunucusu gönderimi kabul etmedi.";
            wiz.sendResult = { ok: false, error: reason, guidance: errorGuidance(reason) };
          }
        } catch (err) {
          wiz.sendResult = { ok: false, error: err.message, guidance: errorGuidance(err.message) };
        }
        wiz.step = "result";
        renderWizard();
      });
    }

    // Result step bindings
    if ($("wiz-retry-back")) {
      $("wiz-retry-back").onclick = () => {
        wiz.step = 4;
        renderWizard();
      };
    }
  }

  window.startMailWizard = async function (runId, rowId) {
    if (!runId || !rowId) throw new Error("Önce sonuçlar listesinden bir cari seçin.");
    const pv = await api("mail-preview", { run: runId, id: rowId });
    const sameRow = wiz.runId === runId && wiz.rowId === rowId;
    wiz.runId = runId;
    wiz.rowId = rowId;
    wiz.meta = pv;
    wiz.testTo = pv.test_to || "";
    wiz.sendResult = null;
    if (!sameRow) {
      if (pv.existing_draft && pv.existing_draft.edited) {
        wiz.subject = pv.existing_draft.subject;
        wiz.body = pv.existing_draft.body;
        wiz.draftId = pv.existing_draft.id;
        wiz.approvedBy = pv.existing_draft.approved_by || "";
        wiz.preparedBy = pv.existing_draft.prepared_by || "";
      } else {
        wiz.subject = pv.subject;
        wiz.body = pv.body;
        wiz.draftId = pv.existing_draft?.id || "";
        wiz.approvedBy = pv.existing_draft?.approved_by || "";
        wiz.preparedBy = pv.existing_draft?.prepared_by || "";
      }
      const existingTo = pv.existing_draft?.to?.length ? pv.existing_draft.to : pv.to;
      wiz.selectedTo = [...(existingTo || [])];
    } else if (!wiz.selectedTo.length && pv.to?.length) {
      wiz.selectedTo = [...pv.to];
    }
    wiz.step = 2;
    switchPage("mail");
    renderWizard();
  };

  window.showMail = async function () {
    renderWizard();
  };

  // --- Dialog & Form helpers for Tracking & Settings ---
  function openMailDialog(title, html) {
    const dlg = $("record-dialog");
    const inner = $("record-inner");
    if (!dlg || !inner) return;
    inner.innerHTML = '<h2>' + esc(title) + '</h2>' + html;
    dlg.showModal();
  }

  function bindForm(id, handler) {
    const f = $(id);
    if (!f) return;
    f.onsubmit = action(async e => {
      const fd = new FormData(f);
      const body = Object.fromEntries(fd.entries());
      f.querySelectorAll('input[type="checkbox"]').forEach(c => { body[c.name] = c.checked; });
      await handler(body, e);
    });
  }

  // --- E-POSTA TAKİBİ SECTION (mounted inside #followup) ---
  window.renderMailTrackingSection = async function (container) {
    if (!container) return;
    mailData = await api("mail-state", {});
    const m = mailData;
    const sentCount = m.outbox.filter(i => i.status === "Gönderildi").length;
    const waitingCount = m.outbox.filter(i => i.status === "Gönderildi" && i.reply === "Yanıt bekleniyor").length;
    const draftCount = m.outbox.filter(i => i.status === "Taslak").length;
    const errCount = m.outbox.filter(i => i.status === "Hata" || i.status === "Engellendi").length;

    const rows = m.outbox.map(i => {
      const sugg = i.suggested_reply && !i.suggested_reply.approved
        ? ' <span class="badge badge-unclaimed">Yanıt önerisi</span>' : "";
      return [
        '<strong>' + esc(i.title) + '</strong>' + (i.is_reminder ? ' <span class="badge badge-overdue">Hatırlatma</span>' : "") +
        '<br><small class="muted">' + esc((i.to || []).join(", ") || "Alıcı eksik") + '</small>',
        esc(mailKinds[i.kind] || i.kind),
        '<span class="' + (mailTone[i.status] ? "error-text" : "") + '">' + esc(i.status) +
        (i.reason ? '<br><small class="muted">' + esc(i.reason) + '</small>' : "") + '</span>',
        esc(i.status === "Gönderildi" ? (i.reply || "Yanıt bekleniyor") : i.test_sent_at ? "Test gönderildi" : "—") + sugg,
        esc(mailTime(i.sent_at || i.created)),
        '<button type="button" data-mail-open="' + esc(i.id) + '">İncele</button>',
      ];
    });

    container.innerHTML =
      '<div class="panel wizard-panel">' +
      '<div class="daily-top"><div><h2>Gönderilen E-postalar ve Yanıtlar</h2>' +
      '<p class="muted">Gönderdiğiniz mutabakat e-postalarını, gelen yanıtları ve geciken hatırlatmaları buradan yönetin.</p></div>' +
      '<div class="actions"><button type="button" class="primary" data-go="results">Yeni e-posta hazırla</button></div></div>' +
      '<div class="kpi-strip" style="margin-bottom:16px">' +
      '<div class="kpi-card ok"><span>Gönderildi</span><strong>' + sentCount + '</strong></div>' +
      '<div class="kpi-card info"><span>Yanıt bekleniyor</span><strong>' + waitingCount + '</strong></div>' +
      '<div class="kpi-card warn"><span>Bekleyen taslak</span><strong>' + draftCount + '</strong></div>' +
      '<div class="kpi-card ' + (errCount ? "bad" : "ok") + '"><span>Dikkat gereken</span><strong>' + errCount + '</strong></div></div>' +
      '<div class="actions" style="margin-bottom:10px">' +
      '<button type="button" data-mail="reminders">Gecikenler için hatırlatma oluştur</button>' +
      (m.settings.imap_host ? '<button type="button" data-mail="imap-poll">Gelen yanıtları kontrol et (IMAP)</button>' : "") +
      '<button type="button" data-mail="weekly-metrics" class="btn-ghost">Haftalık özet</button>' +
      '</div>' +
      '<div id="mail-summary"></div>' +
      (rows.length ? table(["Firma ve alıcı", "Tür", "Durum", "Yanıt", "Zaman", ""], rows)
        : '<div class="empty-guide"><strong>Henüz gönderilmiş veya hazırlanmış bir yanıt yok.</strong>' +
          '<p class="muted">Sonuçlar ekranından bir firmayı seçip "Yanıtı hazırla" dediğinizde hazırladığınız taslaklar ve gönderimler burada listelenir.</p>' +
          '<div class="actions"><button type="button" class="primary" data-go="results">Sonuçlara git</button></div></div>') +
      '</div>';
  };

  // --- AYARLAR: MAIL / SMTP / IMAP / KVKK / TEMPLATES / DIRECTORY ---
  let activeMailSettingsTab = "smtp";

  window.renderMailSettingsSection = async function (container) {
    if (!container) return;
    mailData = await api("mail-state", {});
    const m = mailData;
    const s = m.settings;
    const company = state.runs[0]?.spec?.company || "";

    // Missing setup checklist
    const missingSteps = [];
    if (!s.host) missingSteps.push("E-posta sunucusu (SMTP)");
    if (!s.from_email) missingSteps.push("Gönderen e-posta adresi");
    if (s.user && !m.password_set) missingSteps.push("SMTP şifresi");
    if (s.test_mode && !s.test_to) missingSteps.push("Test alıcısı adresi");

    const setupBanner = missingSteps.length
      ? '<div class="setup-banner"><strong>Kurulumda eksik bilgiler var:</strong> ' + esc(missingSteps.join(" · ")) +
        '<br><small>Aşağıdaki formu doldurup kaydederek tek adımda tamamlayabilirsiniz.</small></div>'
      : '<p class="notice">E-posta gönderim kurulumu hazır' + (s.test_mode ? ' (Test modu açık: ' + esc(s.test_to) + ').' : ' (Canlı gönderim).') + '</p>';

    const tabsHtml =
      '<div class="settings-tabs" role="tablist">' +
      '<button type="button" data-mstab="smtp" aria-selected="' + (activeMailSettingsTab === "smtp") + '">E-posta Gönderim (SMTP)</button>' +
      '<button type="button" data-mstab="contacts" aria-selected="' + (activeMailSettingsTab === "contacts") + '">Alıcı Rehberi (' + m.contacts.length + ')</button>' +
      '<button type="button" data-mstab="templates" aria-selected="' + (activeMailSettingsTab === "templates") + '">E-posta Şablonları</button>' +
      '<button type="button" data-mstab="imap" aria-selected="' + (activeMailSettingsTab === "imap") + '">IMAP, Güvenlik ve KVKK</button>' +
      '</div>';

    let bodyHtml = "";
    if (activeMailSettingsTab === "smtp") {
      bodyHtml =
        setupBanner +
        '<form id="mail-settings-form">' +
        '<div class="grid">' +
        mIn("E-posta sunucusu (SMTP)", "host", s.host, "text", false, "smtp.sirketiniz.com") +
        mIn("Port", "port", s.port, "number") +
        mSel("Bağlantı güvenliği", "security", [["starttls", "STARTTLS (587)"], ["ssl", "SSL/TLS (465)"], ["none", "Şifrelemesiz (yerel test)"]], s.security) +
        mIn("Kullanıcı adı", "user", s.user) +
        '<label>SMTP şifresi<input type="password" name="password" autocomplete="new-password" placeholder="' + (m.password_set ? "Bu oturumda tanımlı" : "Veritabanına yazılmaz") + '"></label>' +
        mIn("Gönderen e-posta adresi", "from_email", s.from_email, "email", false, "muhasebe@sirketiniz.com") +
        mIn("Gönderen adı", "from_name", s.from_name, "text", false, "Şirket Muhasebe") +
        mIn("Test alıcısı (kendi adresiniz)", "test_to", s.test_to, "email", false, "adiniz@sirketiniz.com") +
        '</div>' +
        mArea("E-posta imzası", "signature", s.signature, 3) +
        mChk("Test modu açık (tüm e-postalar yalnızca test alıcısına gider)", "test_mode", s.test_mode) +
        mChk("Fark e-postalarına Excel ve PDF fark ekstresini otomatik ekle", "attach_diff_files", s.attach_diff_files) +
        mChk("Çift kişi onayı zorunlu (hazırlayan ≠ onaylayan)", "require_approver", s.require_approver) +
        '<div class="actions"><button class="primary">Gönderim ayarlarını kaydet</button>' +
        '<button type="button" data-mail="test">Bağlantıyı test et</button></div></form>';
    } else if (activeMailSettingsTab === "contacts") {
      bodyHtml =
        '<p class="muted">Onaylı alıcı rehberi. E-posta sihirbazında bu adresler otomatik getirilir.</p>' +
        '<form id="mail-contact-form"><div class="grid">' +
        mIn("Şirket", "company", company, "text", true) +
        mIn("Cari kodu veya unvan", "name", "", "text", true) +
        mIn("Vergi No (VKN)", "tax_id", "") +
        mSel("Dil", "language", [["tr", "Türkçe"], ["en", "İngilizce"]], "tr") +
        mIn("Onaylı e-postalar (virgülle)", "emails", "", "text", true, "yetkili@firma.com") +
        '</div><div class="actions"><button class="primary">Rehbere ekle</button></div></form>' +
        '<details style="margin-top:12px"><summary>Toplu rehber ekle (her satır: cari;eposta1,eposta2)</summary>' +
        '<form id="mail-bulk-form" style="margin-top:8px">' + mIn("Şirket", "company", company, "text", true) + mArea("Satırlar", "bulk", "", 4) +
        '<div class="actions"><button>Toplu ekle</button></div></form></details>' +
        (m.contacts.length
          ? table(
              ["Cari", "VKN / Kod", "Dil", "Onaylı adresler", ""],
              m.contacts.map(([k, c]) => [
                '<strong>' + esc(c.name) + '</strong><br><small class="muted">' + esc(c.company) + '</small>',
                esc([c.tax_id, c.account].filter(Boolean).join(" / ") || "—"),
                esc((c.language || "tr").toUpperCase()),
                esc((c.emails || []).join(", ")),
                '<button type="button" data-mail-del="' + esc(k) + '">Sil</button> ' +
                '<button type="button" data-mail-kvkk="' + esc(k) + '" class="btn-ghost">KVKK Sil</button>',
              ])
            )
          : empty("Rehberde henüz kayıt yok."));
    } else if (activeMailSettingsTab === "templates") {
      const t = m.templates;
      bodyHtml =
        '<form id="mail-template-form">' +
        '<h3>Mutabıkız şablonu</h3>' + mIn("Konu", "match_subject", t.match.subject) + mArea("Mesaj", "match_body", t.match.body, 6) +
        '<h3>Fark var şablonu</h3>' + mIn("Konu", "diff_subject", t.diff.subject) + mArea("Mesaj", "diff_body", t.diff.body, 8) +
        '<p class="muted">Kullanılabilir alanlar: ' + m.placeholders.map(p => "{{" + esc(p) + "}}").join(" ") + '</p>' +
        '<div class="actions"><button class="primary">Şablonları kaydet</button>' +
        '<button type="button" data-mail="reset-template" class="btn-ghost">Varsayılana dön</button></div></form>';
    } else {
      bodyHtml =
        notice(m.deliverability_notice || "") +
        '<form id="mail-imap-form"><div class="grid">' +
        mIn("IMAP sunucusu (gelen yanıtlar)", "imap_host", s.imap_host) +
        mIn("IMAP Port", "imap_port", s.imap_port, "number") +
        mIn("IMAP kullanıcı adı", "imap_user", s.imap_user) +
        '<label>IMAP şifresi<input type="password" name="imap_password" autocomplete="new-password" placeholder="' + (m.imap_password_set ? "Bu oturumda tanımlı" : "Veritabanına yazılmaz") + '"></label>' +
        mIn("Yanıt adresi (Reply-To)", "reply_to", s.reply_to, "email") +
        mIn("Bilgi (CC) adresleri", "cc", s.cc) +
        mIn("Yanıt bekleme süresi (gün)", "reply_days", s.reply_days, "number") +
        mIn("KVKK saklama süresi (gün)", "retention_days", s.retention_days, "number") +
        mSel("A dosyası kimin kaydı?", "a_side", [["ours", "A = bizim defterimiz, B = karşı taraf"], ["theirs", "A = karşı taraf, B = bizim defterimiz"]], s.a_side) +
        mIn("Barındırılan yanıt URL (opsiyonel)", "hosted_base_url", s.hosted_base_url) +
        '</div>' +
        mChk("İmzalı web yanıt bağlantısını etkinleştir (yalnız sunucu kurulumunda)", "hosted_reply_enabled", s.hosted_reply_enabled) +
        '<p class="muted">Şifreler veritabanına ve yedeğe asla yazılmaz.</p>' +
        '<div class="actions"><button class="primary">Gelişmiş ayarları kaydet</button>' +
        '<button type="button" data-mail="migrate-db" class="btn-ghost">E-posta kayıtlarını SQLite tablolarına aktar</button></div></form>';
    }

    container.innerHTML = '<div class="panel wizard-panel"><h2>E-posta, Rehber ve Güvenlik Ayarları</h2>' + tabsHtml + bodyHtml + '</div>';

    container.querySelectorAll("[data-mstab]").forEach(btn => {
      btn.onclick = () => {
        activeMailSettingsTab = btn.dataset.mstab;
        window.renderMailSettingsSection(container);
      };
    });

    const reloadSettings = async msg => {
      await window.renderMailSettingsSection(container);
      alertUser(msg);
    };
    bindForm("mail-settings-form", async b => { await api("mail-settings", b); await reloadSettings("Gönderim ayarları kaydedildi."); });
    bindForm("mail-imap-form", async b => { await api("mail-settings", b); await reloadSettings("Gelişmiş e-posta ayarları kaydedildi."); });
    bindForm("mail-template-form", async b => { await api("mail-template", b); await reloadSettings("E-posta şablonları kaydedildi."); });
    bindForm("mail-contact-form", async b => { await api("mail-contact", { ...b, actor: mActor() }); await reloadSettings("Alıcı rehbere eklendi."); });
    bindForm("mail-bulk-form", async b => {
      const r = await api("mail-contact", { ...b, actor: mActor() });
      await reloadSettings(r.saved + " kayıt eklendi." + (r.errors.length ? " Hatalar: " + r.errors.join(" ") : ""));
    });
  };

  function openItemModal(item) {
    const editable = ["Taslak", "Hata"].includes(item.status);
    const parts = [
      '<p><strong>Durum:</strong> ' + esc(item.status) + (item.reason ? " · " + esc(item.reason) : "") +
      '<br><strong>Alıcı:</strong> ' + esc((item.to || []).join(", ") || "—") +
      '<br><strong>Hazırlayan:</strong> ' + esc(item.prepared_by || "—") +
      ' · <strong>Onaylayan:</strong> ' + esc(item.approved_by || "—") + '</p>',
    ];
    if (editable) {
      parts.push(
        '<form id="mail-edit-form"><input type="hidden" name="id" value="' + esc(item.id) + '">' +
        mIn("Konu", "subject", item.subject, "text", true) + mArea("Mesaj", "body", item.body, 8) +
        '<div class="actions"><button class="primary">Düzeltmeyi kaydet</button>' +
        (item.status === "Taslak" ? '<button type="button" data-mail-approve="' + esc(item.id) + '">Onayla</button>' : "") +
        (item.to?.length ? '<button type="button" data-mail-one="' + esc(item.id) + '">Gönder</button>' : "") +
        '</div></form>'
      );
    } else {
      parts.push('<h3>' + esc(item.subject) + '</h3><pre class="summary-body">' + esc(item.body) + '</pre>');
    }
    if (item.suggested_reply && !item.suggested_reply.approved) {
      parts.push(
        '<div class="setup-banner"><strong>Gelen Yanıt Önerisi (Onayınızı Bekliyor):</strong> ' +
        esc(item.suggested_reply.classification) + ' — "' + esc(item.suggested_reply.snippet) + '"' +
        '<div class="actions"><button type="button" class="primary" data-mail-approve-sugg="' + esc(item.id) + '">Öneriyi onayla</button></div></div>'
      );
    }
    if (item.status === "Gönderildi") {
      parts.push(
        '<div class="panel" style="margin:12px 0"><h3>Gelen yanıtı çözümle</h3>' +
        '<textarea id="triage-input" rows="3" placeholder="Karşı tarafın e-posta yanıtını buraya yapıştırın…"></textarea>' +
        '<div class="actions"><button type="button" id="triage-run-btn" data-triage-mail="' + esc(item.id) + '">Yanıtı çöz</button></div>' +
        '<div id="triage-out"></div></div>' +
        '<form id="mail-reply-form"><input type="hidden" name="id" value="' + esc(item.id) + '">' +
        mSel("Karşı taraf yanıtı", "reply", strings(mailData.replies), item.reply) +
        mIn("Not", "note", item.reply_note) +
        '<div class="actions"><button class="primary">Yanıt durumunu kaydet</button></div></form>'
      );
    }
    if (item.status === "Gönderiliyor") {
      parts.push(
        notice("Gönderim yarım kaldı. Gönderilmediğinden eminseniz taslağa alabilirsiniz.", true) +
        '<div class="actions"><button type="button" data-mail-act="reset" data-id="' + esc(item.id) + '">Taslağa al</button></div>'
      );
    }
    if (item.status !== "Gönderildi" && item.status !== "Gönderiliyor") {
      parts.push('<div class="actions"><button type="button" data-mail-act="discard" data-id="' + esc(item.id) + '" class="btn-ghost">Taslağı sil</button></div>');
    }
    parts.push('<details><summary>İşlem geçmişi (' + (item.history || []).length + ')</summary>' +
      table(["Zaman", "Kişi", "İşlem", "Ayrıntı"], txt([...(item.history || [])].reverse().map(h => [mailTime(h.at), h.actor || "—", h.event, h.details]))) + '</details>');
    openMailDialog(item.title, parts.join(""));

    const reload = async msg => {
      $("record-dialog").close();
      const trackingHost = $("followup-mail-host");
      if (trackingHost) await window.renderMailTrackingSection(trackingHost);
      alertUser(msg);
    };
    bindForm("mail-edit-form", async b => { await api("mail-item", { ...b, action: "edit", actor: mActor(), role: mRole() }); await reload("Taslak güncellendi."); });
    bindForm("mail-reply-form", async b => { await api("mail-item", { ...b, action: "reply", actor: mActor(), role: mRole() }); await reload("Yanıt durumu kaydedildi."); });
    if ($("triage-run-btn")) {
      $("triage-run-btn").onclick = action(async () => {
        const text = $("triage-input").value.trim();
        const res = await api("ai-triage", { mail_id: item.id, text });
        const r = res.result;
        const claimsHtml = (r.iddialar || []).length
          ? '<ul>' + r.iddialar.map(c => '<li><strong>' + esc(c.metin) + '</strong> — alıntı: <em>"' + esc(c.kanit) + '"</em></li>').join("") + '</ul>'
          : '<p class="muted">Doğrulanmış ek iddia yok.</p>';
        $("triage-out").innerHTML =
          notice("Önerilen sınıf: " + r.sinif) +
          claimsHtml +
          '<details open><summary>Yanıt şablonu önerisi</summary><pre class="summary-body">' + esc(res.template_preview) + '</pre></details>' +
          '<div class="actions"><button type="button" id="triage-apply-btn" class="primary">Öneriyi uygula</button>' +
          '<button type="button" id="triage-reject-btn" class="btn-ghost">Reddet</button></div>';
        $("triage-apply-btn").onclick = action(async () => {
          await api("ai-apply-triage", { mail_id: item.id, sinif: r.sinif, suggestion_id: res.suggestion_id || "", actor: mActor() });
          await reload("Yanıt önerisi uygulandı.");
        });
        $("triage-reject-btn").onclick = action(async () => {
          await api("ai-feedback", { kind: "triage", suggestion_id: res.suggestion_id || "", decision: "red", actor: mActor() });
          $("triage-out").innerHTML = notice("Öneri reddedildi.");
        });
      });
    }
  }

  document.addEventListener("click", e => {
    const btn = e.target.closest("[data-mail],[data-mail-open],[data-mail-del],[data-mail-kvkk],[data-mail-one],[data-mail-act],[data-mail-approve],[data-mail-approve-sugg]");
    if (!btn) return;
    const d = btn.dataset;
    action(async () => {
      const trackingHost = $("followup-mail-host");
      const settingsHost = $("settings-mail-host");
      const refreshTracking = async () => { if (trackingHost) await window.renderMailTrackingSection(trackingHost); };
      const refreshSettings = async () => { if (settingsHost) await window.renderMailSettingsSection(settingsHost); };

      if (d.mailOpen) {
        const item = mailData?.outbox?.find(i => i.id === d.mailOpen);
        if (item) openItemModal(item);
      } else if (d.mailDel) {
        await api("mail-contact", { delete: d.mailDel, actor: mActor() });
        await refreshSettings(); alertUser("Rehber kaydı silindi.");
      } else if (d.mailKvkk) {
        await api("mail-kvkk-erase", { key: d.mailKvkk, actor: mActor() });
        await refreshSettings(); alertUser("KVKK kapsamında iletişim verisi silindi.");
      } else if (d.mailApprove) {
        await api("mail-item", { id: d.mailApprove, action: "approve", actor: mActor(), role: "onaylayan" });
        $("record-dialog").close(); await refreshTracking(); alertUser("Taslak onaylandı.");
      } else if (d.mailApproveSugg) {
        await api("mail-item", { id: d.mailApproveSugg, action: "approve-suggestion", actor: mActor() });
        $("record-dialog").close(); await refreshTracking(); alertUser("Yanıt önerisi onaylandı.");
      } else if (d.mailOne) {
        const r = await api("mail-send", { ids: [d.mailOne], actor: mActor(), role: mRole() });
        $("record-dialog").close(); await refreshTracking();
        alertUser(r.sent ? (r.test ? "Test alıcısına gönderildi." : "E-posta gönderildi.") : "Gönderilemedi; hata kaydına bakın.", !r.sent);
      } else if (d.mailAct) {
        await api("mail-item", { id: d.id, action: d.mailAct, actor: mActor(), role: mRole() });
        $("record-dialog").close(); await refreshTracking(); alertUser("İşlem tamamlandı.");
      } else if (d.mail === "test") {
        await api("mail-test", {}); alertUser("Test e-postası başarıyla gönderildi.");
      } else if (d.mail === "reset-template") {
        await api("mail-template", { reset: true }); await refreshSettings(); alertUser("Varsayılan şablonlar yüklendi.");
      } else if (d.mail === "reminders") {
        const r = await api("mail-reminders", {});
        await refreshTracking();
        if ($("mail-summary")) $("mail-summary").innerHTML = notice("Geciken e-posta: " + r.overdue_count + " · Oluşturulan hatırlatma taslağı: " + r.reminder_drafts);
      } else if (d.mail === "imap-poll") {
        const r = await api("mail-imap-poll", {});
        await refreshTracking();
        if ($("mail-summary")) $("mail-summary").innerHTML = notice("Gelen kutusu kontrol edildi: " + r.fetched + " yeni ileti, " + r.matched + " eşleşen yanıt önerisi.");
      } else if (d.mail === "weekly-metrics") {
        const m = await api("mail-weekly-metrics", {});
        if ($("mail-summary")) {
          $("mail-summary").innerHTML =
            '<div class="kpi-strip" style="margin-bottom:12px">' +
            '<div class="kpi-card info"><span>Gönderilen</span><strong>' + m.emails_sent + '</strong></div>' +
            '<div class="kpi-card ok"><span>Yanıt oranı</span><strong>%' + m.response_rate_pct + '</strong></div>' +
            '<div class="kpi-card warn"><span>Ort. yanıt</span><strong>' + m.avg_response_hours + ' sa</strong></div>' +
            '<div class="kpi-card ok"><span>Kapanan fark</span><strong>' + m.verified_closed_diffs + '</strong></div></div>';
        }
      } else if (d.mail === "migrate-db") {
        const r = await api("mail-migrate-db", {});
        alertUser("SQLite tablo aktarımı tamamlandı: " + r.contacts_migrated + " rehber, " + r.outbox_migrated + " e-posta.");
      }
    })(e);
  });
})();
