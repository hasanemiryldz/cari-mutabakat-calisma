"use strict";
const $ = id => document.getElementById(id);
const esc = v => String(v ?? "—").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const notice = (text, bad = false) => '<p class="notice' + (bad ? ' error' : '') + '">' + esc(text) + '</p>';
const empty = text => '<p class="empty">' + esc(text) + '</p>';
const opt = (items, current = "") => items.map(([k, v]) => '<option value="' + esc(k) + '"' + (k === current ? ' selected' : '') + '>' + esc(v) + '</option>').join("");
const strings = items => items.map(v => [v, v]);
const table = (headers, rows) => '<div class="scroll"><table><thead><tr>' + headers.map(v => '<th scope="col">' + esc(v) + '</th>').join("") +
  '</tr></thead><tbody>' + rows.map(r => '<tr>' + r.map(v => '<td>' + v + '</td>').join("") + '</tr>').join("") + '</tbody></table></div>';
const txt = rows => rows.map(r => r.map(esc));
const list = entries => '<dl>' + entries.map(([k, v]) => '<dt>' + esc(k) + '</dt><dd>' + esc(v) + '</dd>').join("") + '</dl>';
const formatter = new Intl.NumberFormat("tr-TR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const money = n => n == null ? "—" : formatter.format(n / 100);
const displayDate = v => v ? v.split("-").reverse().join(".") : "—";

const pages = {
  control: ["Mutabakat Başlat", "İki ekstre dosyasını yükleyin, farkları hızlıca karşılaştıralım."],
  results: ["Sonuçlar", "Cari bazındaki farkları görün ve seçtiğiniz cari için e-postayı hazırlayın."],
  followup: ["E-posta Takibi", "Gönderilen e-postaları, karşı taraf yanıtlarını ve hatırlatmaları takip edin."],
  closing: ["Kapanış Özeti", "Dönem kapanışına hazır olma durumunu görün ve kanıt paketini indirin."],
  settings: ["Ayarlar", "E-posta gönderimi, onaylı alıcı rehberi, şablonlar ve çalışma alanı ayarları."],
  import: ["Tekil kaynak yükle", "Tek bir dosyayı önizleyip sütunlarını eşleyin."],
  report: ["Fark listesi ve Excel", "Sonuçları filtreleyin ve Excel çıktısı alın."]
};

let config, state, current, upload, shown, applied, selected = "", pendingCheck = false;
let resultPage = 1;
const getForm = id => Object.fromEntries(new FormData($(id)));

function alertUser(text, bad = false) {
  $("message").textContent = text || "";
  $("message").hidden = !text;
  $("message").className = bad ? "error" : "";
}

async function api(path, body, blob = false) {
  const init = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Kontrol-Token": config.token },
    body: JSON.stringify(body)
  };
  const response = await fetch("/api/" + path, init);
  if (!response.ok) throw new Error((await response.json()).error || "İşlem tamamlanamadı.");
  return blob ? response.blob() : response.json();
}

function friendlyError(raw) {
  const text = String(raw || "").trim();
  const low = text.toLocaleLowerCase("tr");
  if (!text || low === "failed to fetch" || low.includes("networkerror")) {
    return "Yerel uygulamaya bağlanılamadı. Uygulamanın açık olduğundan emin olun ve tekrar deneyin.";
  }
  if (low.includes("tarih") && (low.includes("bulunamad") || low.includes("sütun") || low.includes("eşle"))) {
    return "Tarih sütunu bulunamadı. Dosyanızdaki tarihlerin bulunduğu sütunu seçip tekrar deneyin.";
  }
  if (low.includes("tutar") && (low.includes("bulunamad") || low.includes("sütun") || low.includes("eksik"))) {
    return "Tutar sütunu bulunamadı. Dosyanızdaki borç/alacak veya tutar sütununu seçip tekrar deneyin.";
  }
  if (low.includes("şirket")) {
    return text.includes(".") ? text : text + ". Yukarıdaki alana şirket adını yazıp tekrar deneyin.";
  }
  if (low.includes("işlem tamamlanamadı") || low.includes("işlem başarısız")) {
    return "İşlem tamamlanamadı. Girdiğiniz bilgileri kontrol edip tekrar deneyin; yaptığınız düzenlemeler korundu.";
  }
  return text;
}

function action(fn) {
  return async e => {
    e?.preventDefault();
    const submit = e?.submitter || (e?.currentTarget?.tagName === "BUTTON" ? e.currentTarget : null);
    if (submit?.disabled) return;
    if (submit) submit.disabled = true;
    alertUser("");
    try { await fn(e); } catch (err) { alertUser(friendlyError(err.message), true); }
    finally { if (submit) submit.disabled = false; }
  };
}

function switchPage(key) {
  if (!pages[key]) key = "control";
  for (const name in pages) {
    const el = $(name);
    if (el) el.hidden = name !== key;
  }
  $("title").textContent = pages[key][0];
  $("subtitle").textContent = pages[key][1];
  document.querySelectorAll("nav button").forEach(b => b.dataset.page === key ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current"));
  alertUser("");
  if (typeof window.onPageSwitch === "function") window.onPageSwitch(key);
  window.scrollTo(0, 0);
}

function fillSelect(element, items, placeholder) {
  if (!element) return;
  const previous = element.value;
  element.innerHTML = opt([["", placeholder], ...items], previous);
  if (items.some(([k]) => k === previous)) element.value = previous;
}

function selectedColumns() { return [...$("report-columns").querySelectorAll("input:checked")].map(x => x.value); }
function setColumns(cols) { $("report-columns").querySelectorAll("input").forEach(x => x.checked = cols.includes(x.value)); }
function invalidateReport() { $("download").disabled = true; applied = null; $("report-view").innerHTML = empty("Seçili filtrelerle fark listesini oluşturun."); }

function renderControlSource() {
  const form = $("control-form");
  const items = ["a", "b"].map(role => [role, state.sources.find(s => s.id === form.elements[role].value)]).filter(([, s]) => s);
  $("control-source-info").innerHTML = items.length ? table(
    ["Rol", "Dosya türü", "Ölçü", "Tarih alanı", "Sorunlu satır"],
    txt(items.map(([role, s]) => [role.toUpperCase(), config.types[s.spec.kind], config.measures[s.spec.measure], config.fields[s.spec.date_field], s.issues.length]))
  ) : "";
}

async function refreshAliasKeyList() {
  const form = $("control-form");
  const company = form?.elements?.company?.value || current?.spec?.company || state?.runs?.[0]?.spec?.company || "";
  const group = form?.elements?.group?.value || current?.spec?.group || "account";
  try {
    const res = await api("alias-keys", { company, group });
    const dl = $("alias-keys-list");
    if (dl) {
      dl.innerHTML = (res.keys || []).map(k => '<option value="' + esc(k.key) + '">' + esc(k.title + (k.tax_id ? " · VKN " + k.tax_id : "")) + '</option>').join("");
    }
  } catch (_) { }
}

async function refresh() {
  state = await api("state");
  const modeText = state.mode === "Örnek veri" ? "KURGUSAL DEMO VERİSİ" : (state.mode || "Veri yüklenmedi");
  $("mode").textContent = modeText;
  $("demo-banner").hidden = state.mode !== "Örnek veri";
  $("example").checked = state.mode === "Örnek veri";
  $("example").disabled = !!state.mode;

  const sources = state.sources.map(s => [s.id, s.name + " / " + s.sheet + " · " + config.types[s.spec.kind] + " · " + s.id.slice(0, 6)]);
  const runs = state.runs.map(r => [r.id, r.spec.start + " – " + r.spec.end + " · " + r.spec.company + " · " + r.count + " grup · " + r.id.slice(0, 6)]);
  const templates = state.templates.map(t => [t.id, t.name]);

  fillSelect($("control-form").elements.a, sources, "A kaynağını seçin");
  fillSelect($("control-form").elements.b, sources, "Tek kaynak özeti");
  fillSelect($("control-form").elements.template, templates, "Şablon kullanma");
  fillSelect($("import-template"), templates, "Otomatik başlık eşleme");
  fillSelect($("run-choice"), runs, "Çalıştırma seçin");
  fillSelect($("report-form").elements.run, runs, "Çalıştırma seçin");

  $("source-list").innerHTML = sources.length ? table(
    ["Dosya ve sayfa", "Tür", "Aktarılan", "Özet satırı", "Sorunlu satırlar", ""],
    state.sources.map(s => [
      esc(s.name + " / " + s.sheet), esc(config.types[s.spec.kind]), esc(s.valid), esc(s.excluded.length),
      s.issues.length ? '<details><summary>' + s.issues.length + ' satır</summary><ul>' + s.issues.map(i => '<li>' + esc(i.number + " · " + i.error) + '</li>').join("") + '</ul></details>' : "0",
      s.original ? '<button data-original="' + esc(s.id) + '" data-name="' + esc(s.name) + '">Dosyayı indir</button>' : "—"
    ])
  ) : empty("Dosya yüklenmedi.");

  $("alias-list").innerHTML = state.aliases.length ? table(
    ["Şirket", "Gruplama", "A", "B", "Sürüm", ""],
    state.aliases.map(a => [
      ...[a.company, config.groups[a.group], a.a, a.b, "v" + (a.version || 1)].map(esc),
      '<button data-unalias="' + esc(a.id) + '">Eşleştirmeyi kaldır</button>'
    ])
  ) : empty("Onaylanmış cari eşleştirmesi yok.");

  renderControlSource();
  await refreshAliasKeyList();
}

function encode(file, max) {
  if (file.size > max * 1024 * 1024) throw new Error("Dosya en fazla " + max + " MB olmalı.");
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve({ name: file.name, data: r.result.split(",")[1] });
    r.onerror = () => reject(new Error("Dosya okunamadı."));
    r.readAsDataURL(file);
  });
}

function resetValidation() {
  pendingCheck = false; $("validation").innerHTML = ""; $("approval").hidden = true;
}

function renderMeasure(choice) {
  const allowed = $("kind").value === "movement" ? ["net", "amount"] : ["balance"];
  $("measure").innerHTML = opt(allowed.map(k => [k, config.measures[k]]), choice);
}

const fieldAliases = {
  title: ["unvan", "cari unvan", "cari adı", "firma adı", "müşteri adı", "hesap adı"],
  account: ["cari kod", "cari kodu", "hesap kodu", "muhasebe kodu"],
  tax_id: ["vergi numarası", "vergi no", "vkn", "tckn", "vkn/tckn"],
  company: ["şirket", "firma", "kurum"],
  date: ["kayıt tarihi", "işlem tarihi", "fiş tarihi", "tarih"],
  doc_date: ["belge tarihi", "fatura tarihi", "evrak tarihi"],
  voucher: ["fiş numarası", "fiş no", "yevmiye no", "mahsup no"],
  document: ["belge numarası", "belge no", "fatura no", "evrak no"],
  debit: ["borç", "borç tutarı"],
  credit: ["alacak", "alacak tutarı"],
  balance: ["bakiye", "son bakiye", "kalan bakiye"],
  amount: ["işlem tutarı", "tutar", "net tutar"],
  currency: ["para birimi", "döviz", "pb", "döviz türü"],
  status: ["işlem durumu", "durum", "statü"],
  description: ["açıklama", "izahat", "not"],
  sequence: ["kayıt sırası", "sıra", "sıra no"],
  opening: ["devir kaydı", "devir", "açılış"],
  unit: ["birim", "departman", "bölüm"],
  assignee: ["mevcut sorumlu", "sorumlu", "atanan"]
};

function guessFieldIndex(header, key, label, used) {
  const normH = s => s.trim().toLocaleLowerCase("tr");
  const exact = header.findIndex((h, i) => !used.has(i) && normH(h) === normH(label));
  if (exact >= 0) return exact;
  const aliases = fieldAliases[key] || [];
  return header.findIndex((h, i) => !used.has(i) && aliases.some(a => normH(h) === a || normH(h).includes(a)));
}

async function preview(sheet) {
  resetValidation();
  shown = await api("preview", { ...upload, sheet, heading: +$("heading").value });
  $("import-step").hidden = false;
  $("sheet").innerHTML = opt(shown.pages.map(x => [x, x]), shown.sheet);
  const tpl = state.templates.find(t => t.id === $("import-template").value)?.roles[$("role").value];
  const matching = tpl && JSON.stringify(tpl.header) === JSON.stringify(shown.header) && tpl.heading === +$("heading").value;
  if (tpl) {
    $("kind").value = tpl.spec.kind; $("datefield").value = tpl.spec.date_field; renderMeasure(tpl.spec.measure);
  }
  const metaText = shown.meta ? "Kodlama: " + shown.meta.encoding + (shown.meta.delimiter ? " · Ayraç: '" + shown.meta.delimiter + "'" : "") + " · Toplam satır: " + (shown.total_rows ?? shown.rows.length) : "";
  $("preview-data").innerHTML = (metaText ? '<p class="muted">' + esc(metaText) + '</p>' : "") +
    (shown.duplicates.length ? notice("Bu dosyanın aynı sayfası daha önce okundu. Yeniden çalıştırabilirsiniz; sessizce birleştirilmez.") : "") +
    (tpl && !matching ? notice("Şablonla dosya yapısı değişti. Eşlemeler otomatik uygulanmadı; sütunları yeniden seçin.", true) : "") +
    table(["Satır", ...shown.header], txt(shown.rows.map(r => [r.number, ...shown.header.map((_, i) => r.raw[i] || "")])));
  const usedCols = new Set();
  $("mapping").innerHTML = Object.entries(config.fields).map(([k, label]) => {
    const guess = matching || tpl ? -1 : guessFieldIndex(shown.header, k, label, usedCols);
    if (guess >= 0) usedCols.add(guess);
    const idx = matching ? (tpl.mapping[k] ?? -1) : tpl ? -1 : guess;
    return '<label>' + esc(label) + '<select data-field="' + esc(k) + '">' + opt([["", "Eşleştirme yok"], ...shown.header.map((h, i) => [String(i), (i + 1) + " · " + h])], String(idx)) + '</select></label>';
  }).join("");
}

function importBody() {
  return {
    ...upload,
    sheet: shown.sheet,
    heading: +$("heading").value,
    kind: $("kind").value,
    measure: $("measure").value,
    date_field: $("datefield").value,
    number_format: $("number-format")?.value || "auto",
    date_format: $("date-format")?.value || "auto",
    mapping: Object.fromEntries([...$("mapping").querySelectorAll("select")].filter(s => s.value !== "").map(s => [s.dataset.field, +s.value]))
  };
}

function activateTemplate() {
  const form = $("control-form"), t = state.templates.find(t => t.id === form.elements.template.value);
  if (!t) return;
  for (const k of ["company", "bucket", "group", "sign", "currency", "tax_scope", "opening"]) form.elements[k].value = t.spec[k];
  form.elements.statuses.value = t.spec.statuses.join(", ");
  form.elements.tolerance.value = (t.spec.tolerance / 100).toFixed(2).replace(".", ",");
  for (const k of ["start", "end", "a_start", "a_end", "b_start", "b_end"]) form.elements[k].value = "";
  if (!t.roles.b) form.elements.b.value = "";
  form.elements.confirm.checked = false; form.elements.reviewed.checked = false;
  setColumns(t.columns); invalidateReport();
  alertUser("Şablon ayarları uygulandı. Bu çalıştırmanın tarih aralığını ve kaynak kapsamlarını girin.");
}

async function loadRun(id) {
  current = id ? await api("result", { id }) : null;
  resultPage = 1;
  selected = ""; $("detail-view").hidden = true;
  if (!current) {
    $("currency-summary-box").innerHTML = "";
    $("results-view").innerHTML =
      '<div class="empty-guide">' +
      '<strong>Henüz karşılaştırma sonucu yok.</strong>' +
      '<p class="muted">Başlamak için kendi dosyanızı yükleyebilir veya hazır örnek kayıtlarla hemen deneyebilirsiniz.</p>' +
      '<div class="actions"><button type="button" class="primary" data-go="control">Dosya yükle</button>' +
      '<button type="button" id="empty-try-demo-btn">Örnekle dene</button></div></div>';
    if ($("empty-try-demo-btn")) {
      $("empty-try-demo-btn").onclick = () => $("quick-demo-btn")?.click();
    }
    return;
  }
  const r = current;
  const cs = r.currency_summary || {};
  const diffRows = (r.results || []).filter(x => x.result !== "Eşleşti" && x.result !== "Tolerans içi");
  const diffTotalsByCur = {};
  diffRows.forEach(x => {
    const cur = x.currency || "TRY";
    diffTotalsByCur[cur] = (diffTotalsByCur[cur] || 0) + Math.abs(x.delta || 0);
  });
  const totalSummaryStr = Object.entries(diffTotalsByCur)
    .filter(([, amt]) => amt > 0)
    .map(([cur, amt]) => money(amt) + " " + cur)
    .join(" · ");

  const headlineHtml = diffRows.length
    ? '<div class="result-headline has-diff">' +
      '<strong>' + diffRows.length + ' fark bulundu.</strong> ' +
      (totalSummaryStr ? 'İncelenmesi gereken toplam tutar: <strong>' + esc(totalSummaryStr) + '</strong>.' : 'Ayrıntıları aşağıdan inceleyebilirsiniz.') +
      '<small>Bir firmayı seçip "Farkı incele" ile nedeni görebilir veya "Yanıtı hazırla" ile hazır metni alabilirsiniz.</small></div>'
    : '<div class="result-headline all-ok">' +
      '<strong>Tüm kayıtlar eşleşti.</strong> İncelenmesi gereken fark bulunmadı.' +
      '<small>Dilerseniz bir firmayı seçip "Yanıtı hazırla" ile mutabakat teyit metnini kopyalayabilirsiniz.</small></div>';

  const curTableHtml = Object.keys(cs).length ? (
    '<details style="margin:10px 0"><summary>Para birimi bazında özet toplamlar</summary>' +
    table(
      ["Para birimi", "Bizim kayıtlarımız", "Karşı tarafın kayıtları", "Net fark", "İncelenmeli toplam", "Eşleşen", "Fark sayısı"],
      txt(Object.values(cs).map(c => [
        c.currency, money(c.a_total), money(c.b_total), money(c.net_diff), money(c.open_abs_total),
        (c.matched_count || 0) + (c.tolerance_count || 0), c.open_count
      ]))
    ) + '</details>'
  ) : "";

  $("currency-summary-box").innerHTML = headlineHtml + curTableHtml;

  $("results-view").innerHTML =
    '<div class="status-legend">' +
    '<span><span class="badge badge-unclaimed">İncelenmeli</span> Fark var, kontrol gerekiyor</span>' +
    '<span><span class="badge badge-info">Bilgi bekleniyor</span> Karşı taraftan yanıt bekleniyor</span>' +
    '<span><span class="badge badge-due">Doğrulandı</span> Kayıtlar uyumlu veya kapatıldı</span>' +
    '</div>' +
    (r.blocks.length ? notice(r.blocks.join(" "), true) : "") +
    (r.issues.length ? '<details><summary>' + r.issues.length + ' satırda okuma uyarısı var (ayrıntılar)</summary>' + table(["Dosya", "Satır", "Açıklama"], txt(r.issues.map(i => [i.role === "a" ? "Bizim kayıtlarımız" : "Karşı tarafın kayıtları", i.number, i.error]))) + '</details>' : "") +
    '<div class="grid" style="margin-top:10px"><label>Firma ara<input id="control-query" type="search" placeholder="Firma adı veya kodu yazın…"></label>' +
    '<label>Duruma göre filtrele<select id="control-result">' +
    opt([["", "Tümü"], ...strings(config.results)]) + '</select></label></div><div id="control-results-list"></div>';
  $("control-query").oninput = $("control-result").onchange = () => { resultPage = 1; paintControlRows(); };
  paintControlRows();
  $("report-form").elements.run.value = id; invalidateReport();
}

function paintControlRows() {
  const query = $("control-query").value.trim().toLocaleLowerCase("tr"), status = $("control-result").value;
  const rows = current.results.filter(r => (!status || r.result === status) && (!query || (r.title + " " + r.token).toLocaleLowerCase("tr").includes(query)));
  const limit = Math.max(1, Math.ceil(rows.length / 25));
  resultPage = Math.min(limit, Math.max(1, resultPage));
  $("control-results-list").innerHTML = (rows.length ? table(
    ["Unvan ve cari", "Dönem bitişi", "A", "B", "Fark", "Para birimi", "Sonuç", "Takip", ""],
    rows.slice((resultPage - 1) * 25, resultPage * 25).map(x => [
      esc(x.title) + "<br><small>" + esc(x.token) + "</small>",
      ...txt([[displayDate(x.period), money(x.a), money(x.b), money(x.delta), x.currency, x.result, x.status || "—"]])[0],
      '<button data-detail="' + esc(x.id) + '">İncele</button>'
    ])
  ) : empty("Bu kapsamda kontrol sonucu bulunamadı.")) +
    '<div class="actions"><button id="control-prev"' + (resultPage === 1 ? ' disabled' : '') + '>Önceki</button>' +
    '<span>' + resultPage + ' / ' + limit + ' · ' + rows.length + ' grup</span><button id="control-next"' + (resultPage === limit ? ' disabled' : '') + '>Sonraki</button></div>';
  $("control-prev").onclick = () => { resultPage -= 1; paintControlRows(); };
  $("control-next").onclick = () => { resultPage += 1; paintControlRows(); };
}

function sourceRows(role, src, used) {
  if (!src) return "";
  const label = role === "a" ? "Bizim kayıtlarımız" : "Karşı tarafın kayıtları";
  return '<div class="source-block"><h3>' + esc(label) + '</h3><p class="muted">' + esc(src.name + " / " + src.sheet) + '</p>' +
    (src.rows.length ? table(["Satır", "Hesaba dahil", ...src.header], txt(src.rows.map(r => [r.number, used.includes(r.number) ? "Evet" : "Hayır", ...src.header.map((_, i) => r.raw[i] || "")]))) : empty("Bu dosyada bu firmaya ait kayıt yok.")) + '</div>';
}

async function showDetail(id, scroll = false) {
  if (!current) return;
  selected = id;
  const d = await api("detail", { run: current.id, id }), r = d.row, t = d.tracking;
  const candidates = state.runs.slice(0, state.runs.findIndex(x => x.id === current.id));
  let content = '<div class="panel"><h2>' + esc(r.title) + ' · ' + esc(displayDate(r.period)) + '</h2>' +
    '<p>' + esc([r.result, r.reason].filter(Boolean).join(" · ")) + '</p>' +
    (d.reopen_recommended ? notice(d.reopen_warning, true) : "") +
    (r.suggestion.length ? notice("Onay gerektiren olası cari eşleşmeleri: " + r.suggestion.join(", ")) : "") +
    '<div class="split">' + sourceRows("a", d.sources.a, r.used_a) + sourceRows("b", d.sources.b, r.used_b) + '</div>' +
    (d.links.length ? '<h3>Aşamalı satır eşleştirme kanıtı</h3>' + table(
      ["Belge / aday", "Sonuç", "Kural", "Kanıt düzeyi", "A satırları", "B satırları"],
      txt(d.links.map(k => [k.document, k.result, k.rule || "—", k.evidence_status || "—", (k.a || []).join(", "), (k.b || []).join(", ")]))
    ) : "") + '</div>';

  if (!["Eşleşti", "Tek kaynak özeti"].includes(r.result)) {
    content += '<div class="panel"><h2>Bulgu takibi</h2><form id="follow-form"><div class="grid">' +
      '<label>Durum<select name="status">' + opt(strings(config.statuses), t.status || config.statuses[0]) + '</select></label>' +
      '<label>Kapatma kategorisi<select name="category">' + opt([["", "Seçin"], ...strings(config.closing_categories || [])], t.category || "") + '</select></label>' +
      '<label>Sorumlu kişi<input name="owner" value="' + esc(t.owner || "") + '"></label>' +
      '<label>Hedef tarih (isteğe bağlı)<input type="date" name="due_date" value="' + esc(t.due_date || "") + '"></label>' +
      '<label>Kısa işlem notu<textarea name="note">' + esc(t.note || "") + '</textarea></label>' +
      '<label>Kapatma gerekçesi<textarea name="reason">' + esc(t.reason || "") + '</textarea></label>' +
      '<label>Kanıt eki (PDF / belge, ≤ 5 MB)<input type="file" name="file"></label>' +
      '<label>Doğrulama için sonraki kontrol<select name="candidate">' + opt([["", "Çalıştırma bağlama"], ...candidates.map(x => [x.id, x.spec.start + " – " + x.spec.end + " · " + x.id.slice(0, 6)])], t.candidate || "") + '</select></label></div>' +
      '<label class="check"><input type="checkbox" name="corrected"' + (t.corrected ? ' checked' : '') + '> Kullanıcı düzeltme yapıldığını bildiriyor (yeni ekstreyle doğrulanır)</label>' +
      '<p><strong>Doğrulama durumu:</strong> ' + esc(t.verification || "Henüz doğrulama kaydı yok.") + '</p>' +
      '<button class="primary">Takibi kaydet</button></form>' +
      (d.evidence.length ? '<h3>Kanıt ekleri</h3><ul>' + d.evidence.map(e => '<li><button data-evidence="' + esc(e.id) + '" data-filename="' + esc(e.name) + '">' + esc(e.name) + '</button></li>').join("") + '</ul>' : "") +
      '<h3>Karar geçmişi</h3>' + (t.history?.length ? table(
        ["Zaman", "Durum", "Kategori", "Sorumlu", "Not", "Gerekçe", "Doğrulama"],
        txt(t.history.map(h => [h.at, h.status, h.category || "—", h.owner, h.note, h.reason, h.verification]))
      ) : empty("Henüz karar kaydedilmedi.")) + '</div>';
  }
  $("detail-view").innerHTML = content;
  $("detail-view").hidden = false;
  if (scroll) $("detail-view").scrollIntoView({ block: "start" });
  if ($("follow-form")) $("follow-form").onsubmit = action(async () => {
    const data = getForm("follow-form"), file = data.file;
    delete data.file;
    if (file?.size) data.evidence = await encode(file, 5);
    await api("follow", { ...data, id, run: current.id });
    await loadRun(current.id); await showDetail(id); alertUser("Takip kaydı saklandı.");
  });
}

function saveBlob(data, name) {
  const url = URL.createObjectURL(data), link = document.createElement("a");
  link.href = url; link.download = name; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function renderMetrics(rows, pivot) {
  return rows.length ? table(
    [...(pivot ? ["Cari"] : []), "Dönem bitişi", "Para birimi", "Grup", "Hesaba dahil", "Hesap dışı", "A", "B", "Net fark", "Pozitif fark", "Negatif fark"],
    txt(rows.map(r => [...(pivot ? [r.token || "Tümü"] : []), displayDate(r.period), r.currency, r.groups, r.included, r.excluded,
    ...["a", "b", "delta", "positive", "negative"].map(k => money(r[k]))]))
  ) : empty("Bu filtrelerle rapor verisi yok.");
}

async function showReport(filters) {
  const d = await api("report", filters);
  applied = filters; $("download").disabled = false;
  $("report-view").innerHTML = '<div class="panel"><h2>Genel özet</h2>' +
    list([
      ["Çalıştırma", d.run.id],
      ["Seçilen kontrol dönemi", displayDate(d.run.spec.start) + " – " + displayDate(d.run.spec.end)],
      ["Kaynaklar", d.sources.map(s => s.name + " / " + s.sheet).join(" · ")],
      ["Sorunlu satırlar", d.issues.length],
      ...Object.entries(d.counts)
    ]) +
    (d.run.blocks.length ? notice(d.run.blocks.join(" "), true) : "") + renderMetrics(d.totals, false) +
    '<h3>Pivot özeti</h3>' + renderMetrics(d.pivot, true) + '</div>' +
    '<div class="panel"><h2>Kontrol detayları</h2>' + table(
      d.columns.map(k => config.report_fields[k]),
      txt(d.rows.map(r => d.columns.map(k => ["a", "b", "delta"].includes(k) ? money(r[k]) : k === "period" ? displayDate(r[k]) : r[k])))
    ) +
    (d.issues.length ? '<h3>Veri kalitesi</h3>' + table(["Kaynak", "Satır", "Sorun"], txt(d.issues.map(i => [i.role, i.number, i.error]))) : "") + '</div>';
}

async function init() {
  config = await api("config");
  $("kind").innerHTML = opt(Object.entries(config.types)); renderMeasure();
  $("control-form").elements.group.innerHTML = opt(Object.entries(config.groups));
  $("report-form").elements.status.innerHTML = opt([["", "Tümü"], ...strings(config.statuses)]);
  $("report-form").elements.result.innerHTML = opt([["", "Tümü"], ...strings(config.results)]);
  $("report-columns").innerHTML = Object.entries(config.report_fields).map(([k, v]) => '<label class="check"><input type="checkbox" value="' + esc(k) + '">' + esc(v) + '</label>').join("");
  setColumns(config.defaults);
  await refresh();
  await loadRun(state.runs[0]?.id || "");
  invalidateReport();

  document.querySelectorAll("nav button").forEach(b => b.onclick = () => switchPage(b.dataset.page));
  document.addEventListener("click", e => {
    const go = e.target.closest("[data-go]");
    if (go) { e.preventDefault(); switchPage(go.dataset.go); }
  });

  $("preview").onclick = action(async () => {
    const f = $("file").files[0]; if (!f) throw new Error("Önce bir dosya seçin.");
    upload = await encode(f, 10); await preview();
  });
  $("file").onchange = () => { $("import-step").hidden = true; upload = null; resetValidation(); };
  $("heading").onchange = action(() => upload ? preview(shown?.sheet) : undefined);
  $("sheet").onchange = action(e => preview(e.target.value));
  $("role").onchange = $("import-template").onchange = action(() => upload ? preview(shown?.sheet) : undefined);
  $("kind").onchange = () => { renderMeasure(); resetValidation(); };
  $("measure").onchange = $("mapping").onchange = $("datefield").onchange = resetValidation;

  $("validate").onclick = action(async () => {
    const r = await api("validate", importBody());
    pendingCheck = r.valid > 0; $("approval").hidden = !pendingCheck;
    $("partial").checked = false; $("partial-label").hidden = !r.issues.length;
    const rc = r.row_counts || {};
    $("validation").innerHTML = notice(
      (rc.accepted ?? r.valid) + " kabul · " + (rc.review_required ?? 0) + " inceleme gerekli · " +
      (rc.rejected ?? r.issues.length) + " ret · " + (rc.excluded_totals ?? r.excluded.length) + " özet satırı · " +
      (rc.blank_rows ?? 0) + " boş satır",
      !!r.issues.length
    ) + (r.issues.length ? table(["Satır", "Düzeltme gereken alan"], txt(r.issues.map(i => [i.number, i.error]))) : "");
  });

  $("commit").onclick = action(async () => {
    if (!pendingCheck) throw new Error("Önce satırları doğrulayın.");
    const role = $("role").value;
    const r = await api("import", { ...importBody(), allow_partial: $("partial").checked, example: $("example").checked });
    $("import-step").hidden = true; $("file").value = ""; upload = null;
    await refresh(); $("control-form").elements[role].value = r.id; renderControlSource();
    alertUser(r.duplicate ? "Aynı dosya ve eşleme zaten kayıtlı. Mevcut kaynak seçildi." : "Kaynak kaydedildi ve kontrol formunda " + role.toUpperCase() + " rolüne seçildi.");
  });

  const control = $("control-form");
  control.elements.template.onchange = activateTemplate;
  control.elements.a.onchange = control.elements.b.onchange = renderControlSource;
  control.elements.company.onchange = control.elements.group.onchange = refreshAliasKeyList;
  control.onsubmit = action(async () => {
    const run = await api("run", getForm("control-form"));
    await refresh(); $("run-choice").value = run.id; await loadRun(run.id); switchPage("results");
  });

  $("run-choice").onchange = action(e => loadRun(e.target.value));
  $("alias-form").onsubmit = action(async () => {
    const scope = getForm("control-form");
    const company = scope.company || current?.spec?.company || state.runs[0]?.spec?.company || "";
    const group = scope.group || current?.spec?.group || "account";
    await api("alias", { ...getForm("alias-form"), company, group });
    $("alias-form").reset(); await refresh(); alertUser("Onaylı cari eşleştirmesi kaydedildi (yeni çalıştırmalarda uygulanır).");
  });

  document.addEventListener("click", async e => {
    const b = e.target.closest("[data-detail],[data-unalias],[data-evidence],[data-original]");
    if (!b) return;
    await action(async () => {
      if (b.dataset.detail) await showDetail(b.dataset.detail, true);
      if (b.dataset.unalias) { await api("unalias", { id: b.dataset.unalias }); await refresh(); alertUser("Eşleştirme yeni kontrollerden kaldırıldı."); }
      if (b.dataset.evidence) saveBlob(await api("evidence", { id: b.dataset.evidence }, true), b.dataset.filename);
      if (b.dataset.original) saveBlob(await api("original-file", { id: b.dataset.original }, true), b.dataset.name);
    })();
  });

  $("template-form").onsubmit = action(async () => {
    if (!current) throw new Error("Önce bir çalıştırma seçin.");
    await api("save-template", { ...getForm("template-form"), run: current.id, columns: selectedColumns() });
    $("template-form").reset(); await refresh(); alertUser("Kontrol şablonu kaydedildi.");
  });

  $("report-form").onsubmit = action(() => showReport({ ...getForm("report-form"), columns: selectedColumns() }));
  $("report-form").oninput = invalidateReport;
  $("download").onclick = action(async () => { if (applied) saveBlob(await api("xlsx", applied, true), "cari-mutabakat-fark-listesi.xlsx"); });

  switchPage("control");
  finishStartup(false);
}

if (location.protocol !== "file:") init().catch(e => {
  alertUser(e.message, true);
  finishStartup(true);
});
