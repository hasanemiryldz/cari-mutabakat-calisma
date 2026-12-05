"use strict";
/* Mutabakat e-postası (Prompt 1 + Prompt 2): Taslak, SMTP, Ekler, IMAP Yanıt Önerisi, Hatırlatmalar, Çift Göz Onayı, Haftalık Metrikler ve KVKK */

(function () {
  pages.mail = [
    "Mutabakat e-postası",
    "Mutabık veya mutabık değil metnini hazırlayın, onaylayın, SMTP ile gönderin ve karşı taraf yanıtını doğrulayın."
  ];

  let mailData = null;
  let mailRun = "";
  const mailKinds = { match: "Mutabıkız", diff: "Mutabık değiliz" };
  const mailTone = { Taslak: "", Engellendi: " error", Hata: " error", Gönderiliyor: " error" };
  const mailTime = v => (v ? String(v).replace("T", " ").slice(0, 16) : "—");

  function mActor() { return localStorage.getItem("muhasebe_actor") || "kullanici"; }
  function mRole() { return localStorage.getItem("muhasebe_role") || "hazirlayan"; }

  const mIn = (label, name, val = "", type = "text", req = false) =>
    '<label>' + esc(label) + '<input type="' + esc(type) + '" name="' + esc(name) + '" value="' + esc(val ?? "") + '"' + (req ? " required" : "") + '></label>';
  const mSel = (label, name, items, cur = "") =>
    '<label>' + esc(label) + '<select name="' + esc(name) + '">' + opt(items, cur) + '</select></label>';
  const mArea = (label, name, val = "") =>
    '<label>' + esc(label) + '<textarea name="' + esc(name) + '" rows="5">' + esc(val ?? "") + '</textarea></label>';
  const mChk = (label, name, checked = false) =>
    '<label class="check"><input type="checkbox" name="' + esc(name) + '"' + (checked ? " checked" : "") + '> ' + esc(label) + '</label>';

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

  function mailOutbox(m) {
    const runs = state.runs.map(r => [r.id, r.spec.company + " · " + r.spec.start + " – " + r.spec.end + " · " + r.count + " grup"]);
    if (!mailRun || !runs.some(([k]) => k === mailRun)) mailRun = runs[0]?.[0] || "";
    const auto = m.settings.mode === "auto" && m.settings.auto_ack;
    const rows = m.outbox.map(i => {
      const sugg = i.suggested_reply && !i.suggested_reply.approved
        ? ' <span class="badge badge-unclaimed">Öneri: ' + esc(i.suggested_reply.classification) + '</span>' : "";
      return [
        esc(i.title) + (i.is_reminder ? ' <span class="badge badge-overdue">Hatırlatma</span>' : ""),
        esc(mailKinds[i.kind] || i.kind) + " (" + esc((i.language || "tr").toUpperCase()) + ")",
        esc((i.to || []).join(", ") || "—"),
        '<span class="' + (mailTone[i.status] ? "error-text" : "") + '">' + esc(i.status) + (i.reason ? " · " + esc(i.reason) : "") +
          (i.approved_by ? " · Onay: " + esc(i.approved_by) : "") + '</span>',
        esc(i.status === "Gönderildi" ? i.reply : i.test_sent_at ? "Test gönderildi" : "—") + sugg,
        esc(mailTime(i.sent_at || i.created)),
        '<button type="button" data-mail-open="' + esc(i.id) + '">Aç</button>',
      ];
    });
    return (
      '<div class="panel"><div class="daily-top"><h2>Mutabakat E-postaları ve Giden Kutusu</h2>' +
      '<div class="actions"><button type="button" data-go="followup">Fark takibine dön</button></div></div>' +
      (m.settings.test_mode
        ? notice("Test modu açık: e-postalar yalnız " + (m.settings.test_to || "(test alıcısı girilmedi)") + " adresine gider ve bulgu durumunu değiştirmez.")
        : notice("Test modu kapalı: e-postalar gerçek alıcılara gider.", true)) +
      '<div class="grid">' +
      '<label>Kontrol çalıştırması<select id="mail-run">' + opt(runs, mailRun) + '</select></label>' +
      '<label>Aktif rolünüz<select id="mail-actor-role">' + opt([["hazirlayan", "Hazırlayan"], ["onaylayan", "Onaylayan"]], mRole()) + '</select></label>' +
      '</div>' +
      '<div class="actions">' +
      '<button type="button" class="primary" data-mail="prepare">Taslakları hazırla</button>' +
      (auto ? '<button type="button" data-mail="prepare-send">Hazırla ve otomatik gönder</button>' : "") +
      '<button type="button" data-mail="send">Bekleyen taslakları gönder</button>' +
      '<button type="button" data-mail="reminders">Gecikenler için hatırlatma taslağı üret</button>' +
      '<button type="button" data-mail="imap-poll">IMAP gelen yanıtları eşleştir</button>' +
      '<button type="button" data-mail="weekly-metrics">Haftalık pilot ölçüm raporu</button>' +
      '</div>' +
      '<div id="mail-summary"></div>' +
      (rows.length ? table(["Cari", "Tür/Dil", "Alıcı", "Durum", "Yanıt", "Zaman", ""], rows) : empty("Henüz e-posta kaydı yok.")) +
      '</div>'
    );
  }

  function mailContacts(m) {
    const company = state.runs[0]?.spec?.company || "";
    return (
      '<div class="panel"><h2>Cari E-posta Rehberi (VKN / Cari Kod / Çoklu Yetkili / KVKK)</h2>' +
      '<form id="mail-contact-form"><div class="grid">' +
      mIn("Şirket", "company", company, "text", true) +
      mIn("Cari anahtarı veya unvan", "name", "", "text", true) +
      mIn("Vergi No (VKN/TCKN)", "tax_id", "") +
      mIn("Cari Kodu", "account", "") +
      mSel("E-posta Dili", "language", [["tr", "Türkçe"], ["en", "İngilizce (EN)"]], "tr") +
      mIn("Onaylı E-postalar (virgülle çoklu)", "emails", "", "text", true) +
      '</div><div class="actions"><button class="primary">Rehbere ekle</button></div></form>' +
      '<details style="margin-top:8px"><summary>Toplu ekle (her satır: cari_anahtarı;eposta1,eposta2)</summary>' +
      '<form id="mail-bulk-form">' + mIn("Şirket", "company", company, "text", true) + mArea("Satırlar", "bulk") +
      '<div class="actions"><button>Toplu ekle</button></div></form></details>' +
      (m.contacts.length
        ? table(
            ["Şirket", "Anahtar/Unvan", "VKN / Kod", "Dil", "Onaylı E-postalar", "İşlem"],
            m.contacts.map(([k, c]) => [
              esc(c.company),
              esc(c.name),
              esc([c.tax_id, c.account].filter(Boolean).join(" / ") || "—"),
              esc((c.language || "tr").toUpperCase()),
              esc((c.emails || []).join(", ")),
              '<button type="button" data-mail-del="' + esc(k) + '">Sil</button> ' +
              '<button type="button" data-mail-kvkk="' + esc(k) + '">KVKK Sil</button>',
            ])
          )
        : empty("Rehber boş. Onaylı e-posta adresi olmayan cariler için taslak engellenir.")) +
      '</div>'
    );
  }

  function mailSettingsForm(m) {
    const s = m.settings;
    return (
      '<div class="panel"><h2>SMTP, IMAP, Güvenlik ve KVKK Ayarları</h2>' +
      notice(m.deliverability_notice || "") +
      '<form id="mail-settings-form"><div class="grid">' +
      mIn("SMTP sunucusu", "host", s.host) +
      mIn("SMTP Port", "port", s.port, "number") +
      mSel("Bağlantı güvenliği", "security", [["starttls", "STARTTLS (587)"], ["ssl", "SSL/TLS (465)"], ["none", "Şifrelemesiz (yalnız yerel test)"]], s.security) +
      mIn("SMTP kullanıcı adı", "user", s.user) +
      '<label>SMTP şifresi<input type="password" name="password" autocomplete="new-password" placeholder="' + (m.password_set ? "Bu oturumda tanımlı" : "Veritabanına yazılmaz") + '"></label>' +
      mIn("Gönderen adresi", "from_email", s.from_email, "email") +
      mIn("Gönderen adı", "from_name", s.from_name) +
      mIn("Yanıt adresi (Reply-To)", "reply_to", s.reply_to, "email") +
      mIn("Bilgi (CC) adresleri", "cc", s.cc) +
      mIn("Yanıt süresi (gün)", "reply_days", s.reply_days, "number") +
      mIn("Tek seferde üst sınır", "max_per_send", s.max_per_send, "number") +
      mIn("KVKK saklama süresi (gün)", "retention_days", s.retention_days, "number") +
      mSel("A kaynağı kimin kaydı?", "a_side", [["ours", "A = bizim defterimiz, B = karşı taraf"], ["theirs", "A = karşı taraf, B = bizim defterimiz"]], s.a_side) +
      mSel("Gönderim modu", "mode", [["review", "Taslak hazırla, ben onaylayıp göndereyim"], ["auto", "Onaysız otomatik gönder"]], s.mode) +
      mIn("Test alıcısı", "test_to", s.test_to, "email") +
      mIn("IMAP sunucusu (opsiyonel)", "imap_host", s.imap_host) +
      mIn("IMAP Port", "imap_port", s.imap_port, "number") +
      mIn("IMAP kullanıcı adı", "imap_user", s.imap_user) +
      '<label>IMAP şifresi<input type="password" name="imap_password" autocomplete="new-password" placeholder="' + (m.imap_password_set ? "Bu oturumda tanımlı" : "Veritabanına yazılmaz") + '"></label>' +
      mIn("Barındırılan yanıt URL (opsiyonel)", "hosted_base_url", s.hosted_base_url) +
      '</div>' +
      mArea("İmza", "signature", s.signature) +
      mChk("Test modu açık: tüm e-postalar yalnız test alıcısına gitsin ([TEST] önekiyle)", "test_mode", s.test_mode) +
      mChk("Fark e-postalarına küçük Excel (.xlsx) ve PDF fark ekstresini otomatik ekle", "attach_diff_files", s.attach_diff_files) +
      mChk("Çift göz onayı zorunlu (hazırlayan ≠ onaylayan)", "require_approver", s.require_approver) +
      mChk("İmzalı web yanıt bağlantısını etkinleştir (yalnız barındırılan sürümde açın; yerelde kapalıdır)", "hosted_reply_enabled", s.hosted_reply_enabled) +
      mChk("Onaysız otomatik gönderimde sorumluluğun bende olduğunu kabul ediyorum", "auto_ack", s.auto_ack) +
      '<p class="muted">Şifreler veritabanına ve yedeğe asla yazılmaz (' + esc(m.env) + ' / ' + esc(m.imap_env) + ').</p>' +
      '<div class="actions"><button class="primary">Ayarları kaydet</button>' +
      '<button type="button" data-mail="test">Test e-postası gönder</button>' +
      '<button type="button" data-mail="migrate-db">E-posta kayıtlarını SQLite tablolarına aktar</button></div></form></div>'
    );
  }

  function mailTemplateForm(m) {
    const t = m.templates;
    return (
      '<div class="panel"><details><summary><strong>Metin Şablonları ({{alan}} yer tutucuları)</strong></summary>' +
      '<form id="mail-template-form" style="margin-top:10px">' +
      '<h3>Mutabıkız metni</h3>' + mIn("Konu", "match_subject", t.match.subject) + mArea("Metin", "match_body", t.match.body) +
      '<h3>Mutabık değiliz metni</h3>' + mIn("Konu", "diff_subject", t.diff.subject) + mArea("Metin", "diff_body", t.diff.body) +
      '<p class="muted">Kullanılabilir alanlar: ' + m.placeholders.map(p => "{{" + esc(p) + "}}").join(" ") +
      '. Rakamlar ve belgeler yalnızca deterministik karşılaştırma sonucundan gelir.</p>' +
      '<div class="actions"><button class="primary">Şablonları kaydet</button>' +
      '<button type="button" data-mail="reset-template">Varsayılana dön</button></div></form></details></div>'
    );
  }

  window.showMail = async function () {
    mailData = await api("mail-state", {});
    const m = mailData;
    $("mail").innerHTML = mailOutbox(m) + mailContacts(m) + mailSettingsForm(m) + mailTemplateForm(m);

    if ($("mail-actor-role")) {
      $("mail-actor-role").onchange = e => localStorage.setItem("muhasebe_role", e.target.value);
    }
    bindForm("mail-settings-form", async b => { await api("mail-settings", b); await showMail(); alertUser("Gönderim ayarları kaydedildi."); });
    bindForm("mail-template-form", async b => { await api("mail-template", b); await showMail(); alertUser("Şablonlar kaydedildi."); });
    bindForm("mail-contact-form", async b => { await api("mail-contact", { ...b, actor: mActor() }); await showMail(); alertUser("Rehbere eklendi."); });
    bindForm("mail-bulk-form", async b => {
      const r = await api("mail-contact", { ...b, actor: mActor() });
      await showMail();
      alertUser(r.saved + " kayıt eklendi." + (r.errors.length ? " Hatalar: " + r.errors.join(" ") : ""), !!r.errors.length);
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
        mIn("Konu", "subject", item.subject, "text", true) + mArea("Metin", "body", item.body) +
        '<div class="actions"><button class="primary">Düzeltmeyi kaydet</button>' +
        (item.status === "Taslak" ? '<button type="button" data-mail-approve="' + esc(item.id) + '">Onaylayan olarak onayla</button>' : "") +
        (item.to?.length ? '<button type="button" data-mail-one="' + esc(item.id) + '">Bu e-postayı gönder</button>' : "") +
        '</div></form>'
      );
    } else {
      parts.push('<h3>' + esc(item.subject) + '</h3><pre style="white-space:pre-wrap">' + esc(item.body) + '</pre>');
    }
    if (item.suggested_reply && !item.suggested_reply.approved) {
      parts.push(
        '<div class="notice"><strong>Gelen E-posta Yanıt Önerisi (İnsan Onayı Bekliyor):</strong> ' +
        esc(item.suggested_reply.classification) + ' — "' + esc(item.suggested_reply.snippet) + '"' +
        '<div class="actions"><button type="button" class="primary" data-mail-approve-sugg="' + esc(item.id) + '">Öneriyi onayla ve kaydet (bulguyu otomatik kapatmaz)</button></div></div>'
      );
    }
    if (item.status === "Gönderildi") {
      parts.push(
        '<div class="panel" style="margin:10px 0"><h3>Yanıtı çöz (Fark Asistanı — yalnız öneri)</h3>' +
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
        notice("Gönderim ortada kesildi. Sunucu kayıtlarından gitmediğini doğruladıysanız taslağa alın.", true) +
        '<div class="actions"><button type="button" data-mail-act="reset" data-id="' + esc(item.id) + '">Gönderilmedi, taslağa al</button></div>'
      );
    }
    if (item.status !== "Gönderildi" && item.status !== "Gönderiliyor") {
      parts.push('<div class="actions"><button type="button" data-mail-act="discard" data-id="' + esc(item.id) + '">Taslağı sil</button></div>');
    }
    parts.push('<h3>Olay Geçmişi</h3>' + table(["Zaman", "Aktör", "Olay", "Ayrıntı"], txt([...(item.history || [])].reverse().map(h => [mailTime(h.at), h.actor || "—", h.event, h.details]))));
    openMailDialog(item.title + " · " + (mailKinds[item.kind] || ""), parts.join(""));

    const reload = async msg => { $("record-dialog").close(); await showMail(); alertUser(msg); };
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
          notice("Sınıf: " + r.sinif + " (" + res.source + ")" + (res.dropped_claims ? " · " + res.dropped_claims + " kanıtsız iddia atıldı" : "")) +
          claimsHtml +
          '<details open><summary>Sabit cevap şablonu önizlemesi (' + esc(r.sablon) + ')</summary><pre style="white-space:pre-wrap">' + esc(res.template_preview) + '</pre></details>' +
          '<div class="actions"><button type="button" id="triage-apply-btn" class="primary">Öneriyi uygula</button>' +
          '<button type="button" id="triage-reject-btn">Reddet</button></div>';
        $("triage-apply-btn").onclick = action(async () => {
          await api("ai-apply-triage", { mail_id: item.id, sinif: r.sinif, suggestion_id: res.suggestion_id || "", actor: mActor() });
          await reload("Triyaj önerisi insan onayıyla uygulandı (bulgu otomatik kapatılmadı).");
        });
        $("triage-reject-btn").onclick = action(async () => {
          await api("ai-feedback", { kind: "triage", suggestion_id: res.suggestion_id || "", decision: "red", actor: mActor() });
          $("triage-out").innerHTML = notice("Öneri reddedildi ve kaydedildi.");
        });
      });
    }
  }

  document.addEventListener("click", e => {
    const btn = e.target.closest("[data-mail],[data-mail-open],[data-mail-del],[data-mail-kvkk],[data-mail-one],[data-mail-act],[data-mail-approve],[data-mail-approve-sugg]");
    if (!btn) return;
    const d = btn.dataset;
    action(async () => {
      if (d.mailOpen) {
        const item = mailData?.outbox?.find(i => i.id === d.mailOpen);
        if (item) openItemModal(item);
      } else if (d.mailDel) {
        await api("mail-contact", { delete: d.mailDel, actor: mActor() });
        await showMail(); alertUser("Rehber kaydı silindi.");
      } else if (d.mailKvkk) {
        await api("mail-kvkk-erase", { key: d.mailKvkk, actor: mActor() });
        await showMail(); alertUser("KVKK kapsamında kişisel iletişim verisi silindi ve erişim günlüğüne işlendi.");
      } else if (d.mailApprove) {
        await api("mail-item", { id: d.mailApprove, action: "approve", actor: mActor(), role: "onaylayan" });
        $("record-dialog").close(); await showMail(); alertUser("Taslak onaylandı.");
      } else if (d.mailApproveSugg) {
        await api("mail-item", { id: d.mailApproveSugg, action: "approve-suggestion", actor: mActor() });
        $("record-dialog").close(); await showMail(); alertUser("Yanıt önerisi onaylanarak kaydedildi.");
      } else if (d.mailOne) {
        const r = await api("mail-send", { ids: [d.mailOne], actor: mActor(), role: mRole() });
        $("record-dialog").close(); await showMail();
        alertUser(r.sent ? (r.test ? "Test alıcısına gönderildi." : "E-posta gönderildi.") : "Gönderilemedi; hata kaydına bakın.", !r.sent);
      } else if (d.mailAct) {
        await api("mail-item", { id: d.id, action: d.mailAct, actor: mActor(), role: mRole() });
        $("record-dialog").close(); await showMail(); alertUser("İşlem tamamlandı.");
      } else if (d.mail === "test") {
        await api("mail-test", {}); alertUser("Test e-postası gönderildi.");
      } else if (d.mail === "reset-template") {
        await api("mail-template", { reset: true }); await showMail(); alertUser("Varsayılan şablonlar yüklendi.");
      } else if (d.mail === "prepare" || d.mail === "prepare-send") {
        mailRun = $("mail-run").value;
        if (!mailRun) throw new Error("Önce bir kontrol çalıştırması seçin.");
        const r = await api("mail-prepare", { run: mailRun, send: d.mail === "prepare-send", actor: mActor(), role: mRole() });
        await showMail();
        $("mail-summary").innerHTML = notice(r.drafts + " taslak hazır · " + r.blocked + " engelli · " + r.kept + " korundu.");
      } else if (d.mail === "send") {
        const r = await api("mail-send", { actor: mActor(), role: mRole() });
        await showMail();
        alertUser(r.sent + " e-posta " + (r.test ? "test alıcısına " : "") + "gönderildi" + (r.failed ? ", " + r.failed + " hata." : "."), !!r.failed);
      } else if (d.mail === "reminders") {
        const r = await api("mail-reminders", {});
        await showMail();
        $("mail-summary").innerHTML = notice("Vadesi geçen e-posta: " + r.overdue_count + " · Üretilen hatırlatma taslağı: " + r.reminder_drafts);
      } else if (d.mail === "imap-poll") {
        const r = await api("mail-imap-poll", {});
        await showMail();
        $("mail-summary").innerHTML = notice("IMAP tarandı: " + r.fetched + " yeni ileti okundu, " + r.matched + " yanıt önerisi eşleştirildi.");
      } else if (d.mail === "weekly-metrics") {
        const m = await api("mail-weekly-metrics", {});
        $("mail-summary").innerHTML =
          '<div class="kpi-strip">' +
          '<div class="kpi-card info"><span>Gönderilen E-posta</span><strong>' + m.emails_sent + '</strong></div>' +
          '<div class="kpi-card ok"><span>Yanıt Oranı</span><strong>%' + m.response_rate_pct + '</strong></div>' +
          '<div class="kpi-card warn"><span>Ort. Yanıt Süresi</span><strong>' + m.avg_response_hours + ' sa</strong></div>' +
          '<div class="kpi-card ok"><span>Doğrulanan Kapanış</span><strong>' + m.verified_closed_diffs + '</strong></div></div>' +
          '<p class="muted">' + esc(m.note) + ' · Reddedilen eşleştirme sayısı: ' + m.rejected_alias_count + '</p>';
      } else if (d.mail === "migrate-db") {
        const r = await api("mail-migrate-db", {});
        alertUser("SQLite tablo geçişi tamamlandı: " + r.contacts_migrated + " rehber, " + r.outbox_migrated + " e-posta, " + r.events_migrated + " olay aktarıldı.");
      }
    })(e);
  });
})();
