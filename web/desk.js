"use strict";
Object.assign(pages,{
  home:["Genel bakış","Açık işlere ve son kontrollere erişin."],
  documents:["Dosyalar ve belgeler","PDF arşivini, Excel/CSV kaynaklarını ve muhasebe kayıtlarını tek yerden bulun."],
  operations:["Fiş ve işlemler","Fişleri, sorumluları ve yerel işlem durumlarını yönetin."],
  "missing-work":["Eksik evrak","Açık talepleri, beklenen belgeleri ve inceleme sonuçlarını izleyin."],
  "routing-work":["Yönlendirme","Sorumlu eşleşmelerini doğrulanmış kurallarla inceleyin."],
  returns:["İade ve düzeltmeler","Talep, kabul ve belgeyle doğrulanan gerçekleşmeleri ayrı izleyin."],
  service:["Hizmet gideri kontrolü","Teyitli kapanışları hizmet dönemleriyle karşılaştırın."],
  "report-hub":["Rapor merkezi","Rapor türünü seçin veya kayıtlı bir görünümü açın."],
  "desk-reports":["İş ve belge raporları","Yerel kayıtları filtreleyin, Excel alın veya yazdırın."],
  settings:["Şablonlar ve ayarlar","Kontrol geçmişi, rapor ayarları ve çalışma alanı yedeği."]
});
const navigate=switchPage;
const routeSlugs={home:"genel-bakis",documents:"belgeler",import:"veri-kaynaklari",operations:"islemler",
  "missing-work":"eksik-evrak","routing-work":"yonlendirme",returns:"iadeler",control:"muhasebe-kontrolleri",
  results:"kontrol-gecmisi",service:"hizmet-giderleri","report-hub":"raporlar","desk-reports":"raporlar/is-ve-belge",
  report:"raporlar/muhasebe",settings:"ayarlar"};
const routes=Object.fromEntries(Object.entries(routeSlugs).map(([key,slug])=>[slug,key]));
switchPage=function(key,{fromLocation=false}={}){
  navigate(key);
  if(!fromLocation && location.hash!=="#"+routeSlugs[key]) history.pushState(null,"","#"+routeSlugs[key]);
  const parents={import:"documents",results:"control",report:"report-hub","desk-reports":"report-hub"};
  if(parents[key]) document.querySelector('nav [data-page="'+parents[key]+'"]')?.setAttribute("aria-current","page");
  if(state && config) deskPage(key).catch(e=>alertUser(e.message,true));
};
function openLocation(){
  const section=routes[location.hash.slice(1)]||"home";
  if($(section).hidden) switchPage(section,{fromLocation:true});
}
window.addEventListener("popstate",openLocation);
window.addEventListener("hashchange",openLocation);
let deskOptions, serviceData, deskReportArgs;
const deskLists={};
const todayISO=()=>{const now=new Date();return [now.getFullYear(),String(now.getMonth()+1).padStart(2,"0"),String(now.getDate()).padStart(2,"0")].join("-")};
const editMoney=v=>v==null?"":(v/100).toFixed(2).replace(".",",");
const itemButton=(kind,id,label="İncele")=>'<button type="button" data-record="'+esc(kind)+'" data-id="'+esc(id)+'">'+esc(label)+'</button>';
const jump=(page,label)=>'<button type="button" data-go="'+esc(page)+'">'+esc(label)+'</button>';
const reportShortcut=kind=>'<div class="actions"><button type="button" data-report-area="'+esc(kind)+'" data-from-module="true">Bu modülün raporunu aç</button></div>';
const input=(label,name,value="",type="text",required=false)=>'<label>'+esc(label)+'<input name="'+esc(name)+'" value="'+esc(value??"")+'" type="'+esc(type)+'"'+(required?' required':'')+'></label>';
const select=(label,name,items,value="")=>'<label>'+esc(label)+'<select name="'+esc(name)+'">'+opt(items,value)+'</select></label>';
const area=(label,name,value="")=>'<label>'+esc(label)+'<textarea name="'+esc(name)+'">'+esc(value??"")+'</textarea></label>';
const check=(label,name,on=false,disabled=false)=>'<label class="check"><input name="'+esc(name)+'" type="checkbox"'+(on?' checked':'')+(disabled?' disabled':'')+'>'+esc(label)+'</label>';
const submit=label=>'<div class="actions"><button class="primary">'+esc(label)+'</button></div>';
const hiddenField=(name,value)=>'<input type="hidden" name="'+esc(name)+'" value="'+esc(value||"")+'">';
const optionsFor=(bucket,current="",first="Seçin")=>[["",first],...(deskOptions?.[bucket]||[]).map(x=>[x.id,bucket==="documents"?x.name:x.number+" · "+x.title+" · "+x.company])];
const exampleBox=()=>check("Kurgusal örnek veri","example",state.mode==="Örnek veri",!!state.mode);
const moneyFields=new Set(["asked","accepted","realized","remaining","cash","offset","credit_note","net","vat","other_tax","gross"]);

function onForm(id,task,feedback){
  const form=$(id);
  if(!form) return;
  form.onsubmit=async event=>{
    event.preventDefault();
    const button=event.submitter;
    if(button?.disabled) return;
    if(button) button.disabled=true;
    const box=form.querySelector(".form-feedback");
    if(box) box.textContent="İşleniyor…";
    alertUser("");
    try {
      const data=Object.fromEntries(new FormData(form));
      if(form.elements.example?.checked) data.example=true;
      await task(data);
      if(feedback) alertUser(feedback);
      if(box) box.textContent="";
    } catch(e) {
      if(box){box.textContent=e.message;box.className="form-feedback notice error"}
      else alertUser(e.message,true);
    } finally {
      if(button) button.disabled=false;
    }
  };
}
const feedbackBox='<div class="form-feedback" role="status"></div>';
const formOf=(id,content,cta)=>'<form id="'+esc(id)+'">'+content+submit(cta)+feedbackBox+'</form>';
async function optionsRefresh(){deskOptions=await api("desk-options",{});}
function deskHeading(title,body,id=""){return '<div class="panel"'+(id?' id="'+esc(id)+'"':'')+'><h2>'+esc(title)+'</h2>'+body+'</div>'}
function openingModal(title,content){
  $("record-inner").innerHTML='<h2 id="dialog-heading">'+esc(title)+'</h2>'+content;
  $("record-dialog").setAttribute("aria-labelledby","dialog-heading");
  if(!$("record-dialog").open) $("record-dialog").showModal();
  $("record-dialog").scrollTop=0;
}
async function syncDesk(){
  await refresh();
  await optionsRefresh();
  const pageName=Object.keys(pages).find(x=>!$(x).hidden);
  if(pageName) await deskPage(pageName);
}
function renderRows(areaName,rows,fields){
  if(!rows.length) return empty("Bu kapsamda kayıt bulunamadı.");
  const labels=config.desk.labels;
  return table([...fields.map(x=>labels[x]||x),""],rows.map(r=>[
    ...fields.map(k=>esc(moneyFields.has(k)?money(r[k]):["date","due"].includes(k)?displayDate(r[k]):r[k]??"—")),
    itemButton(r.area||areaName,r.id)
  ]));
}
function pager(result,id){
  const pages=Math.ceil(result.total/result.size)||1;
  if(pages<=1) return '<p class="muted">'+esc(result.total)+" kayıt</p>";
  return '<div class="actions"><button data-pager="'+esc(id)+'" data-page-no="'+(result.page-1)+'"'+(result.page<=1?' disabled':'')+
    '>Önceki</button><span>'+result.page+' / '+pages+' · '+result.total+' kayıt</span><button data-pager="'+esc(id)+
    '" data-page-no="'+(result.page+1)+'"'+(result.page>=pages?' disabled':'')+'>Sonraki</button></div>';
}
const listDefaults={
  documents:["name","kind","title","period","status"],
  operations:["name","title","kind","date","source_status","status","owner"],
  missing:["operation_number","kind","contact","days","due","status"],
  routing:["operation_number","title","actual","expected","status"],
  returns:["title","currency","asked","accepted","realized","remaining","status"]
};
function listForm(name){
  const selected=deskLists[name]||{};
  const statusSets={documents:config.desk.docStates,operations:config.desk.opStates,missing:["Belge bekleniyor","Kapandı"],
    routing:config.desk.routeStates,returns:["Yanıt bekleniyor","Gerçekleşme bekleniyor","Kısmi gerçekleşme","Gerçekleşti"]};
  const types=name==="documents"||name==="missing"?config.desk.documents:name==="operations"?config.desk.operations:[];
  return formOf("filter-"+name,'<div class="grid">'+input("Kayıtlarda ara","query",selected.query)+input("Şirket","company",selected.company)+
    input("Dönem","period",selected.period,"month")+(types.length?select("Tür","kind",[["","Tümü"],...strings(types)],selected.kind):"")+
    select("Durum","status",[["","Tümü"],...strings(statusSets[name]||[])],selected.status)+
    select("İş listesi","queue",[["","Tümü"],["open","Açık işler"],["due","Hedef tarihi yaklaşan veya geçen"]],selected.queue)+'</div>',"Listeyi filtrele")+
    '<div id="list-'+esc(name)+'"></div>';
}
async function loadList(name,page=1){
  if(!$("list-"+name)) return;
  const result=await api("desk-list",{...deskLists[name],area:name,page});
  $("list-"+name).innerHTML=renderRows(name,result.rows,listDefaults[name])+pager(result,name);
}
function wireList(name){
  onForm("filter-"+name,async form=>{deskLists[name]=form;await loadList(name)});
  return loadList(name);
}
async function doSearch(page=1){
  const result=await api("search",{...getForm("desk-search"),page});
  $("search-results").innerHTML='<p class="muted">Kullanılan kapsam · '+esc(result.scope)+'</p>'+
    renderRows("",result.rows,["name","company","kind","period","status","source"])+pager(result,"search");
}
function impactPanel(impact,measurements){
  const currencies=Object.entries(impact.money).filter(([,m])=>m.found||m.asked||m.open_difference);
  const p=impact.process;
  const cards=currencies.map(([cur,m])=>{
    const tl=v=>money(v)+" "+cur;
    const metrics=[["İncelemeye konu ücret",m.found],["Nakit iade ve faturadan düşüm",m.settled],["Kabul edilen kalan",m.collectible]];
    return '<div class="impact-card"><h3>'+esc(cur)+'</h3><div class="impact-metrics">'+metrics.map(([label,v])=>
      '<div><span>'+esc(label)+'</span><strong>'+esc(tl(v))+'</strong></div>').join("")+'</div>'+
      '<details><summary>Tutar ayrıntıları</summary>'+list([
      ["Henüz talep edilmemiş",tl(m.unclaimed)],
      ["Talep edilen",tl(m.asked)],["Karşı tarafın kabul ettiği",tl(m.accepted)],["Kabul edilmeyen kısım",tl(m.reduced)],
      ["Yanıt bekleyen talep",tl(m.awaiting)],["İade faturası (ayrı belge türü)",tl(m.credit_note)],
      ["Belgeyle kaydedilen tüm gerçekleşmeler",tl(m.realized)],["Nakit/düşüm oranı (talebe göre)",m.rate==null?"—":"%"+m.rate],
      ["Açık mutabakat farkı (mutlak toplam)",tl(m.open_difference)]])+'</details></div>';
  }).join("");
  const time=measurements.delta_seconds;
  const measured=time==null?"Henüz ölçüm yok":formatDuration(Math.abs(time))+(time<0?" daha uzun":time>0?" kazanım":" fark");
  return deskHeading("Etki özeti",
    (cards?'<div class="impact-grid">'+cards+'</div>':empty("Tutarı görmek için hizmet gideri dosyası yükleyin veya iade talebi açın."))+
    '<div class="measurement-strip"><div><strong>Ölçülen süre · '+esc(measured)+'</strong>'+
    '<p class="muted">'+esc(measurements.count?measurements.count+" karşılaştırılabilir iş kaydı":"Aynı iş için mevcut yöntem ve uygulama sürelerini kaydedin.")+
    '</p></div><button data-measurements>Ölçümler</button></div>'+
    '<details><summary>Süreç göstergeleri</summary>'+list([["Hedef tarihi geçmiş açık iş",p.overdue],["Açık evrak talebi",p.missing_open],
      ["Açık evrakta ortalama bekleme",p.missing_avg_days==null?"—":p.missing_avg_days+" gün"],
      ["Sonraki veriyle doğrulanan düzeltme",p.verified_corrections]])+'</details>');
}
function formatDuration(seconds){
  const whole=Math.floor(seconds/60);
  return (whole?whole+" dk ":"")+(seconds%60)+" sn";
}
async function openMeasurements(){
  const result=(await api("daily",{})).measurements;
  openingModal("Pilot süre ölçümleri",
    '<p>Dosya hazırlama, kontrol veya inceleme adımını ayrı ölçün. İki yöntemde aynı kapsamı ve aynı başlangıç/bitiş ölçütünü kullanın.</p>'+
    (result.rows.length?table(["Dönem","İş","Mevcut yöntem","Uygulama","Ölçüm notu"],
      txt(result.rows.map(r=>[r.period,r.name,formatDuration(r.baseline_seconds),formatDuration(r.product_seconds),r.note]))):empty("Henüz kaydedilmiş ölçüm yok."))+
    formOf("pilot-time-form",'<div class="grid">'+input("Dönem","period",todayISO().slice(0,7),"month",true)+
      input("İş ve kapsam","name","","text",true)+input("Mevcut yöntem (saniye)","baseline_seconds","","number",true)+
      input("Uygulama (saniye)","product_seconds","","number",true)+'</div>'+area("Ölçüm notu","note")+
      check("İş, veri kapsamı ve başlangıç/bitiş ölçütü aynı","confirmed"),"Ölçümü kaydet"));
  onForm("pilot-time-form",async data=>{
    await api("pilot-measurement",{...data,confirmed:!!data.confirmed});
    if(!$("home").hidden) await showHome();
    await openMeasurements();
  });
}
function auditButton(kind,id,run=""){
  return '<button type="button" data-audit-kind="'+esc(kind)+'" data-audit-id="'+esc(id)+'" data-audit-run="'+esc(run)+'">Kanıt paketi</button>';
}
function openAudit(record){
  openingModal("Kanıt paketi",
    '<p>Özet, kaynak satırları, bağlı iade/karar geçmişi ve SHA-256 kontrol listesi bir ZIP dosyasına alınır.</p>'+
    formOf("audit-form",check("Özgün kaynak dosyalarını ve bağlı belgeleri de ekle","include_originals")+
      '<p class="muted">Özgün dosyalarda bu kayıt dışındaki bilgiler de bulunabilir. Paket bu bilgisayara indirilir.</p>',"ZIP indir"));
  onForm("audit-form",async data=>{
    const blob=await api("audit-bundle",{...record,include_originals:!!data.include_originals},true);
    saveBlob(blob,"muhasebe-kanit-"+record.id.slice(0,12)+".zip");
  });
}
function recurringPanel(series){
  return deskHeading("Farklı aylarda tekrar eden ücretler",
    series.length ? '<p class="muted">Aynı abonelik ve kapanış için kaynakta görülen aylar. Eksik aylar için tahmin yapılmaz.</p>'+
    series.map(row=>'<details class="recurrence"><summary>'+esc(row.sub+" · "+row.months.length+" ay · "+money(row.amount)+" "+row.currency)+'</summary>'+
      list([["Görülen aylar",row.months.join(", ")],["Kapanış",displayDate(row.closed)],["Henüz talep edilmemiş",money(row.unclaimed)+" "+row.currency],
        ["İlk talepten sonra faturalanan satır",row.after_claim_count]])+
      table(["Hizmet ayı","Fatura ve kaynak satır","Tutar",""],row.evidence.map(f=>[
        esc(f.month),esc(f.invoice+" · "+f.source.file+" / "+f.source.sheet+" / satır "+f.source.row),
        esc(money(f.amount)+" "+row.currency),itemButton("service",f.id,"Kanıtı incele")
      ]))+'</details>').join(""):empty("Bir abonelik için iki farklı, belgelenmiş hizmet ayı bulunduğunda burada görünür."));
}
function actionsPanel(items){
  if(!items?.length) return deskHeading("Bugün yapılacaklar",empty("Geciken veya yeni talep gerektiren iş bulunmuyor."));
  return deskHeading("Bugün yapılacaklar",'<ul class="priority-list">'+items.map(a=>{
    const title=a.action==="claim"?"Abonelik "+a.sub+" · "+money(a.amount)+" "+a.currency:a.title;
    const control=a.action==="claim"
      ?'<button class="primary" data-new="returns" data-service-case="'+esc(a.id)+'" data-title="'+esc(a.sub)+'" data-currency="'+esc(a.currency)+'" data-asked="'+esc(a.amount)+'">Talep aç</button>'
      :itemButton(a.area,a.id);
    return '<li><div><span class="badge badge-'+esc(a.priority)+'">'+esc(a.badge)+'</span><strong>'+
      esc(title)+'</strong><small>'+esc(a.detail)+'</small></div>'+control+'</li>';
  }).join("")+'</ul>');
}
async function showHome(){
  const data=await api("daily",{});
  const cards=[["operations","Açık işlemler","operations"],["missing","Eksik evrak","missing-work"],
    ["returns","Açık iadeler","returns"],["findings","İnceleme bekleyen farklar","results"]];
  const queues=[["due","Vadesi yaklaşan işler","operations","due"],["awaiting","Yanıt bekleyen iadeler","returns"],
    ["routing","Yönlendirme incelemesi","routing-work"]];
  const queueAction=([k,label,p,focus])=>'<button data-queue="'+esc(k)+'" data-go="'+esc(p)+'" data-focus="'+
    esc(focus||"")+'">'+esc(label)+' <strong>'+data.counts[k]+'</strong></button>';
  $("daily").innerHTML='<div class="home-focus">'+actionsPanel(data.actions)+impactPanel(data.impact,data.measurements)+'</div>'+
    recurringPanel(data.recurring)+'<div class="daily-top"><h2>İş listeleri</h2><div class="actions">'+
    '<button class="primary" data-new="documents">PDF yükle</button><button data-executive-xlsx>Yönetici raporu (Excel)</button>'+
    jump("report-hub","Rapor merkezi")+'</div></div>'+
    '<div class="desk-tiles">'+cards.map(([k,label,p])=>
      '<button data-queue="'+esc(k)+'" data-go="'+esc(p)+'"><span>'+esc(label)+'</span><strong>'+data.counts[k]+'</strong></button>').join("")+'</div>'+
    '<div class="queue-actions">'+queues.map(queueAction).join("")+'</div>'+
    deskHeading("Kayıt ara",formOf("desk-search",'<div class="search-query"><label>Arama<input name="query" type="search" placeholder="Örn. Mart KDV-2 veya bekleyen iadeler"></label></div>'+
      '<details><summary>Arama filtreleri</summary><div class="grid">'+input("Şirket","company")+input("Dönem","period","","month")+
      select("Kayıt alanı","area",[["","Tümü"],...Object.entries(config.desk.kinds)])+'</div></details>',"Ara")+'<div id="search-results"></div>')+
    '<div class="daily-columns"><div>'+
    deskHeading("Yaklaşan ve geçen hedef tarihler",renderRows("",data.due,["name","title","due","status"]))+
    deskHeading("İnceleme bekleyen farklar",data.findings.length?table(["Unvan","Dönem bitişi","Sonuç",""],data.findings.map(f=>[
      ...[f.title,displayDate(f.period),f.status].map(esc),'<button data-accounting="'+esc(f.run+":"+f.result)+'">Bulguyu aç</button>'
    ])):empty("İnceleme bekleyen muhasebe farkı yok."))+'</div><div class="daily-side">'+
    deskHeading("Son dosyalar",data.sources.length?'<ul class="quick-list">'+data.sources.map(r=>
      '<li>'+(r.area==="documents"?itemButton(r.area,r.id,r.name):jump(r.area==="service"?"service":"import",r.name))+'</li>').join("")+'</ul>':empty("Henüz dosya yok."))+
    deskHeading("Son kontroller",data.runs.length?'<ul class="quick-list">'+data.runs.map(r=>
      '<li><button data-current-run="'+esc(r.id)+'">'+esc(r.company+" · "+displayDate(r.start)+" – "+displayDate(r.end))+'</button></li>').join("")+'</ul>':empty("Henüz kontrol çalıştırılmadı."))+'</div></div>';
  onForm("desk-search",()=>doSearch());
}
async function showDocuments(){
  $("documents").innerHTML=deskHeading("Belge merkezi",'<div class="actions"><button class="primary" data-new="documents">PDF yükle</button>'+
    jump("import","Excel / CSV kaynakları")+'</div><p class="muted">PDF’ler kayıt bilgileriyle arşivlenir. İçerik ayrıştırma ve OCR kapsam dışıdır.</p>'+reportShortcut("documents"))+
    deskHeading("Belge envanteri",listForm("documents"));
  await wireList("documents");
}
async function showOperations(currentTab="operations"){
  const section={operations:"operations",missing:"missing-work",routing:"routing-work"}[currentTab];
  let setup="";
  if(currentTab==="operations"){
    setup='<div class="actions"><button class="primary" data-new="operations">İşlem ekle</button><button data-new="operation-import">Tablodan işlem oluştur</button></div>'+
      '<p class="muted">Uygulama durumu yerel takibi ifade eder. Kaynak sistem durumu ayrı görüntülenir.</p>';
  }else if(currentTab==="missing"){
    setup='<div class="actions"><button class="primary" data-new="missing">Evrak talebi aç</button></div>';
  }else{
    await optionsRefresh();
    const rules=deskOptions.rules.filter(r=>r.active);
    setup='<div class="actions"><button data-new="route-rule">Doğrulanmış kural ekle</button><button class="primary" data-scan-route>Yönlendirmeleri kontrol et</button></div>'+
      '<details><summary>Etkin kurallar</summary>'+(rules.length?table(["Şirket","Birim","Tür","Beklenen","Dayanak",""],rules.map(r=>[
        ...[r.company,r.unit,r.kind,r.expected,r.basis].map(esc),'<button data-disable-rule="'+esc(r.id)+'">Devre dışı bırak</button>'
      ])):empty("Etkin kural yok. Kuralsız işlemler hata olarak işaretlenmez."))+'</details>';
  }
  $(section).innerHTML=deskHeading(config.desk.kinds[currentTab],setup+reportShortcut(currentTab))+
    deskHeading("Kayıt listesi",listForm(currentTab),currentTab+"-panel");
  await wireList(currentTab);
}
async function showReturns(){
  $("returns").innerHTML=deskHeading("Düzeltme talepleri",'<div class="actions"><button class="primary" data-new="returns">Talep ekle</button>'+
    jump("service","Hizmet gideri bulguları")+'</div>'+reportShortcut("returns"))+deskHeading("İade ve düzeltme listesi",listForm("returns"));
  await wireList("returns");
}
async function deskPage(pageName){
  if(pageName==="home") return showHome();
  if(pageName==="documents") return showDocuments();
  if(pageName==="operations") return showOperations();
  if(pageName==="missing-work") return showOperations("missing");
  if(pageName==="routing-work") return showOperations("routing");
  if(pageName==="returns") return showReturns();
  if(pageName==="settings") return showSettings();
  if(pageName==="report-hub") return showReportHub();
  if(pageName==="desk-reports") return setupDeskReport();
  if(pageName==="report"){
    const runs=$("report-form").elements.run;
    if(!runs.value&&state.runs.length) runs.value=state.runs[0].id;
  }
  if(pageName==="service") return showService();
}


function newForm(kind,seed={}){
  const desk=config.desk;
  const op=deskOptions.operations.find(x=>x.id===seed.operation);
  const operationOptions=()=>select("İlişkili işlem","operation",optionsFor("operations","",kind==="missing"?"İşlem seçin":"Bağlantı yok"),seed.operation);
  const source=state.sources;
  const boxes={
    operations:()=>'<div class="grid">'+input("Şirket","company","","text",true)+input("Unvan","title","","text",true)+
      select("İşlem türü","kind",strings(desk.operations))+input("Belge / fiş numarası","number","","text",true)+
      input("İşlem tarihi","date",todayISO(),"date",true)+input("Dönem","period","","month")+input("Birim","unit")+
      input("Kaynak sistem durumu","source_status")+input("Kaynakta mevcut sorumlu","current_owner")+select("Yerel takip durumu","status",strings(desk.opStates))+
      input("Takip sorumlusu","owner")+input("Hedef tarih","due","","date")+input("Sonraki adım","next")+area("Not","note")+'</div>'+exampleBox(),
    documents:()=>'<div class="grid">'+input("Şirket","company",op?.company||"","text",true)+select("Belge türü","kind",strings(desk.documents))+
      input("Belge tarihi","date",todayISO(),"date",true)+input("İlgili dönem","period","","month")+input("Unvan","title",op?.title||"")+
      input("Belge / fiş numarası","number",op?.number||"")+operationOptions()+
      '<label>PDF dosyası<input type="file" accept=".pdf,application/pdf" name="file" required></label>'+area("Açıklama","note")+'</div>'+exampleBox(),
    missing:()=>'<div class="grid">'+operationOptions()+select("Beklenen belge türü","kind",strings(desk.documents))+
      input("Kimden bekleniyor","contact","","text",true)+input("Talep tarihi","date",todayISO(),"date",true)+
      input("Hedef tarih","due","","date")+area("Not","note")+'</div>',
    returns:()=>'<div class="grid">'+operationOptions()+input("Şirket","company",seed.company||op?.company||"")+
      input("Unvan / abonelik","title",seed.title||op?.title||"")+input("Talep tarihi","date",todayISO(),"date",true)+input("Hedef tarih","due","","date")+
      input("Para birimi","currency",seed.currency||"TRY")+input("Talebe konu tutar","asked",editMoney(seed.asked),"text",true)+
      input("Vergi hariç","net")+input("KDV","vat")+input("Diğer vergiler","other_tax")+input("Kaynak toplamı","gross")+area("Not","note")+'</div>'+
      (seed.service?hiddenField("service",seed.service):"")+(seed.accounting?hiddenField("accounting",seed.accounting):"")+exampleBox(),
    "operation-import":()=>'<div class="grid">'+select("Excel/CSV kaynağı","source",[["","Kaynak seçin"],...source.map(s=>[s.id,s.name+" / "+s.sheet])])+
      input("Şirket","company","","text",true)+select("İşlem türü","kind",strings(desk.operations))+input("Kaynakta yoksa birim","unit")+
      '</div><p class="muted">Aynı numara, unvan, cari ve tarihteki satırlar aynı izleme kaydında birleşir.</p>',
    "route-rule":()=>'<div class="grid">'+input("Şirket","company","","text",true)+input("Birim","unit","","text",true)+
      select("İşlem türü","kind",strings(desk.operations))+input("Beklenen sorumlu","expected","","text",true)+
      area("Kural dayanağı / gerekçesi","reason")+'</div>'+check("Bu kuralın kapsamını ve beklenen sorumluyu doğruladım","confirmed")
  };
  return formOf("new-record",boxes[kind](),"Kaydet");
}
async function addRecord(kind,seed={}){
  await optionsRefresh();
  const keys={operations:["İşlem ekle","operation"],documents:["PDF yükle","document"],missing:["Evrak talebi aç","missing"],
    returns:["İade veya düzeltme talebi aç","return"],"operation-import":["Tablodan işlem oluştur","operation-import"],
    "route-rule":["Yönlendirme kuralı ekle","route-rule"]};
  const [title,endpoint]=keys[kind];
  openingModal(title,newForm(kind,seed));
  onForm("new-record",async body=>{
    if(kind==="documents") body.file=await encode(body.file,10);
    const result=await api(endpoint,body);
    await syncDesk();
    if(kind==="operation-import"){
      openingModal("İşlem aktarımı sonucu",list([["Yeni işlem",result.added],["Mevcut işlem",result.duplicates],["Dışarıda kalan satır",result.skipped.length]])+
        (result.skipped.length?table(["Satır","Neden"],txt(result.skipped.map(x=>[x.number,x.reason]))):""));
    }else if(kind==="route-rule"){
      $("record-dialog").close();
      alertUser("Yönlendirme kuralı kaydedildi.");
    }else await openRecord(kind,result.id);
  });
}


async function initDesk(){
  if(location.hash&&routes[location.hash.slice(1)]!=="home") openLocation();
  else if(!$("daily").innerHTML) await showHome();
}
const deskButtons="[data-go],[data-new],[data-record],[data-original],[data-pdf],[data-pager],[data-current-run],[data-report-area],"+
  "[data-case-accounting],[data-accounting],[data-service-upload],[data-scan-route],[data-disable-rule],[data-save-preset],"+
  "[data-open-preset],[data-open-template],[data-desk-download],[data-desk-print],[data-backup],[data-copy-request],[data-audit-id],[data-measurements],[data-executive-xlsx]";
document.addEventListener("click",async event=>{
  const button=event.target.closest(deskButtons);
  if(!button||button.disabled) return;
  const d=button.dataset;
  try{
    if(d.go){
      if(d.queue==="awaiting") deskLists.returns={status:"Yanıt bekleniyor"};
      if(["missing","routing","operations","due","returns"].includes(d.queue)){
        const target=d.queue==="due"?"operations":d.queue;
        deskLists[target]={queue:d.focus==="due"?"due":"open"};
      }
      switchPage(d.go);
      if(d.queue==="findings"&&state.runs.length){
        $("run-choice").value=state.runs[0].id;
        await loadRun(state.runs[0].id);
      }
    }else if(d.reportArea){
      const source=deskLists[d.reportArea]||{};
      const filters=Object.fromEntries(["query","company","period","kind","status"].filter(k=>source[k]).map(k=>[k,source[k]]));
      switchPage("desk-reports");
      setupDeskReport({area:d.reportArea,filters:d.fromModule?filters:{},group:d.reportArea==="overview"?"module":"status"});
    }
    else if(d.record) await openRecord(d.record,d.id);
    else if(d.auditId) openAudit({kind:d.auditKind,id:d.auditId,run:d.auditRun||""});
    else if("measurements" in d) await openMeasurements();
    else if(d.new) await addRecord(d.new,{operation:d.operation,service:d.serviceCase,title:d.title,currency:d.currency,asked:d.asked?Number(d.asked):null});
    else if(d.caseAccounting) await addRecord("returns",{accounting:d.caseAccounting,title:d.title,company:d.company,currency:d.currency,asked:+d.asked});
    else if(d.accounting||d.currentRun){
      if($("record-dialog").open) $("record-dialog").close();
      const [run,result]=(d.accounting||d.currentRun).split(":");
      switchPage("results");$("run-choice").value=run;await loadRun(run);
      if(result) await showDetail(result,true);
    }else if(d.pager){
      if(d.pager==="search") await doSearch(+d.pageNo);
      else if(d.pager==="service"){servicePage=+d.pageNo;paintService()}
      else await loadList(d.pager,+d.pageNo);
    }else if(d.pdf) await openPDF(d.pdf,d.name,!!d.downloadPdf,+d.pdfPage||1);
    else if(d.original) saveBlob(await api("original-file",{id:d.original,service:!!d.serviceSource},true),d.name);
    else if("serviceUpload" in d) serviceUpload();
    else if("scanRoute" in d){
      const r=await api("route-review",{});
      await showOperations("routing");
      alertUser(r.created+" yeni inceleme · "+r.existing+" kayıtlı · "+r.matching+" uyumlu · "+r.no_rule+
        " kuralsız · "+r.no_owner+" mevcut sorumlusu eksik.");
    }else if(d.disableRule){await api("route-rule",{id:d.disableRule});await showOperations("routing");alertUser("Kural yeni kontroller için devre dışı.")}
    else if(d.savePreset) savePreset(d.savePreset);
    else if(d.openPreset) openPreset(d.openPreset);
    else if(d.openTemplate){switchPage("control");$("control-form").elements.template.value=d.openTemplate;activateTemplate()}
    else if("deskDownload" in d&&deskReportArgs) saveBlob(await api("desk-xlsx",deskReportArgs,true),"calisma-alani-rapor.xlsx");
    else if("executiveXlsx" in d) saveBlob(await api("executive-xlsx",{},true),"yonetici-etki-kurtarma-raporu-"+todayISO()+".xlsx");
    else if("deskPrint" in d&&deskReportArgs) window.print();
    else if("backup" in d) saveBlob(await api("backup",{},true),"muhasebe-yedek-"+todayISO()+".json");
    else if("copyRequest" in d){
      const field=$("request-copy");field.select();
      if(navigator.clipboard) await navigator.clipboard.writeText(field.value);
      else document.execCommand("copy");
      button.textContent="Metin kopyalandı";
    }
  }catch(e){
    if($("record-dialog").open){
      let box=$("record-inner").querySelector(".dialog-error");
      if(!box){box=document.createElement("p");box.className="dialog-error notice error";box.setAttribute("role","alert");$("record-inner").prepend(box)}
      box.textContent=e.message;
    }else alertUser(e.message,true);
  }
});
$("pdf-dialog").addEventListener("close",()=>{$("pdf-stage").replaceChildren()});
if(state) initDesk().catch(e=>alertUser(e.message,true));
const histView=item=>'<h3>Geçmiş</h3>'+(item.history?.length?table(["Zaman","Olay","Açıklama"],
  txt([...item.history].reverse().map(h=>[h.at,h.event,h.details]))):empty("Kayıt geçmişi yok."));
function rowLinks(d,kind){
  const buttons=[];
  if(kind!=="operations"&&d.operation) buttons.push(itemButton("operations",d.operation.id,d.operation.number+" · ilişkili işlem"));
  buttons.push(...d.documents.filter(doc=>doc.id!==d.item.id).map(doc=>itemButton("documents",doc.id,doc.name)));
  for(const [family,items] of Object.entries(d.relations)){
    buttons.push(...items.filter(item=>item.id!==d.item.id).map(item=>itemButton(family,item.id,
      family==="missing"?item.kind+" · evrak":family==="returns"?"Düzeltme talebi":"Yönlendirme incelemesi")));
  }
  return buttons.length?'<div class="actions">'+buttons.join("")+'</div>':"";
}
function docDetail(item){
  return list([["Şirket",item.company],["Unvan",item.title],["Tür",item.kind],["Dönem",item.period],["Tarih",displayDate(item.date)],
    ["Belge numarası",item.number],["Açıklama",item.note]])+
    '<div class="actions"><button data-pdf="'+esc(item.id)+'" data-name="'+esc(item.name)+'">PDF aç</button>'+
    '<button data-pdf="'+esc(item.id)+'" data-download-pdf="true" data-name="'+esc(item.name)+'">PDF indir</button></div>'+
    '<h3>Belge incelemesi</h3><p class="muted">İnceleme kararı yerel çalışma alanına kaydedilir.</p>'+
    formOf("record-edit",'<div class="grid">'+select("İnceleme durumu","status",strings(config.desk.docStates),item.status)+
      select("İlişkili işlem","operation",optionsFor("operations","", "Bağlantı yok"),item.operation)+area("İnceleme notu","note",item.review_note)+'</div>',"İncelemeyi kaydet");
}
function operationDetail(item){
  return list([["Şirket",item.company],["Unvan",item.title],["Birim",item.unit],["Tarih",displayDate(item.date)],["Tür",item.kind],
    ["Dönem",item.period],["Kaynak durumu",item.source_status||"Kaynakta yok"]])+
    '<div class="actions"><button data-new="documents" data-operation="'+esc(item.id)+'">Belge bağla</button><button data-new="missing" data-operation="'+esc(item.id)+
    '">Evrak talebi aç</button><button data-new="returns" data-operation="'+esc(item.id)+'">Düzeltme talebi aç</button></div>'+
    '<h3>Yerel işlem takibi</h3><p class="muted">Yerel durum değişikliği Logo veya PaperWork kaydını güncellemez.</p>'+
    formOf("record-edit",'<div class="grid">'+select("Takip durumu","status",strings(config.desk.opStates),item.status)+
      input("Takip sorumlusu","owner",item.owner)+input("Kaynakta mevcut sorumlu","current_owner",item.current_owner)+
      input("Hedef tarih","due",item.due,"date")+input("Sonraki adım","next",item.next)+area("Not / gerekçe","note",item.note)+'</div>',"Takibi kaydet")+
    (item.refs.length?'<h3>Kaynak satırları</h3>'+table(["Dosya","Sayfa","Satır",""],item.refs.map(r=>[
      ...[r.name,r.sheet,r.row].map(esc),'<button data-original="'+esc(r.id)+'" data-name="'+esc(r.name)+'">Dosyayı indir</button>'
    ])):"");
}
function missingDetail(item,operation){
  const matching=deskOptions.documents.filter(doc=>doc.kind===item.kind&&doc.company.trim().toLocaleLowerCase("tr")===operation.company.trim().toLocaleLowerCase("tr")
    && (!doc.operation||doc.operation===operation.id));
  const request=[item.contact+",",operation.number+" numaralı "+operation.title+" işlemi için "+item.kind+" türündeki evrakı iletebilir misiniz?",
    item.due?"Hedef tarih "+displayDate(item.due)+".":"",item.note].filter(Boolean).join("\n");
  return list([["İşlem",operation.number],["Beklenen belge",item.kind],["Kimden",item.contact],["Talep tarihi",displayDate(item.date)],
    ["Hedef tarih",displayDate(item.due)],["Durum",item.status],["Not",item.note],["Kapatma",item.resolution]])+
    '<h3>Talep metni</h3><label>Seçilebilir talep metni<textarea id="request-copy" readonly>'+esc(request)+'</textarea></label><button data-copy-request>Metni kopyala</button>'+
    '<h3>Belgeyi doğrula ve kapat</h3><p class="muted">Listelenen belgeler adaydır. Kapatmadan önce ilgili dosyayı açıp inceleyin.</p>'+
    (matching.length?'<div class="actions">'+matching.map(doc=>itemButton("documents",doc.id,doc.name)).join("")+'</div>':empty("Türü ve şirketi uyumlu bir belge yüklenmedi."))+
    (item.status!=="Kapandı"?formOf("record-edit",'<div class="grid">'+select("Doğrulanan belge","document",
      [["","Belge seçin"],...matching.map(doc=>[doc.id,doc.name])],item.document)+area("İnceleme gerekçesi","note",item.resolution)+'</div>',"Eksikliği kapat"):"");
}
function routeDetail(item){
  return list([["Mevcut sorumlu",item.actual],["Beklenen sorumlu",item.expected],["Kural gerekçesi",item.basis],["Durum",item.status]])+
    '<p class="muted">Karar, inceleme önerisi olarak saklanır.</p>'+
    formOf("record-edit",'<div class="grid">'+select("İnceleme kararı","status",strings(config.desk.routeStates),item.status)+
      area("Kullanıcı gerekçesi","reason",item.note)+'</div>',"Kararı kaydet");
}
function returnDetail(item){
  const receipts=table(["Tarih","Tür","Tutar","Referans",""],item.receipts.map(r=>[
    ...[displayDate(r.date),r.kind,money(r.amount)+" "+item.currency,r.reference].map(esc),itemButton("documents",r.document,"Kanıtı aç")
  ]));
  const draft=[
    "Konu: "+item.company+" · "+item.title+" · İade / Düzeltme Talebi ("+money(item.asked)+" "+item.currency+")",
    "",
    "Merhaba,",
    item.accepted==null
      ? item.company+" adına "+item.title+" kaydı için "+displayDate(item.date)+" tarihli "+money(item.asked)+" "+item.currency+" tutarlı iade/düzeltme talebimizi incelemenize sunarız."
      : item.remaining>0
        ? item.company+" adına "+item.title+" kaydında kabul edilen "+money(item.accepted)+" "+item.currency+" tutarın "+money(item.realized)+" "+item.currency+" kısmı gerçekleşmiştir. Kalan "+money(item.remaining)+" "+item.currency+" için iade/düzeltme belgesinin iletilmesini rica ederiz."
        : item.company+" adına "+item.title+" kaydındaki "+money(item.accepted)+" "+item.currency+" tutarlı düzeltme tamamlanmıştır.",
    item.source_ref?"Dayanak / kaynak referansı: "+item.source_ref:"",
    item.due?"Hedef tarih: "+displayDate(item.due):"",
    item.note?"Açıklama: "+item.note:""
  ].filter(v=>v!==null&&v!==undefined&&v!=="").join("\n");
  return list([["Şirket",item.company],["Unvan",item.title],["Durum",item.status],["Para birimi",item.currency],["Talep",money(item.asked)],
    ["Kabul",money(item.accepted)],["Gerçekleşen",money(item.realized)],["Kalan",money(item.remaining)],["İade faturası",money(item.credit_note)],
    ["Nakit tahsilat",money(item.cash)],["Faturadan düşüm",money(item.offset)],["Vergi hariç",money(item.net)],["KDV",money(item.vat)],
    ["Diğer vergiler",money(item.other_tax)],["Kaynak toplamı",money(item.gross)],["Kaynak",item.source_ref||"—"]])+
    '<div class="actions">'+auditButton("returns",item.id)+'</div>'+
    (item.service?'<div class="actions">'+itemButton("service",item.service,"Hizmet gideri bulgusu")+'</div>':"")+
    (item.accounting?'<div class="actions"><button data-accounting="'+esc(item.accounting)+'">Muhasebe bulgusu</button></div>':"")+
    '<h3>Karşı tarafa talep / takip yazısı</h3><label>E-posta veya yazı taslağı<textarea id="request-copy" readonly>'+esc(draft)+'</textarea></label><div class="actions"><button data-copy-request>Talep yazısını kopyala</button></div>'+
    '<h3>Karşı tarafın yanıtı</h3>'+formOf("record-edit",'<div class="grid">'+input("Kabul edilen tutar","accepted",editMoney(item.accepted))+
      input("Hedef tarih","due",item.due,"date")+area("Yanıt","response",item.response)+area("Not","note",item.note)+'</div>',"Talebi güncelle")+
    '<h3>Gerçekleşme belgeleri</h3>'+(item.receipts.length?receipts:empty("Belgeyle doğrulanmış gerçekleşme yok."))+
    (item.remaining>0?formOf("receipt-form",'<div class="grid">'+select("Gerçekleşme belgesi","document",
      optionsFor("documents","","Belge seçin").filter(([id])=>!id||deskOptions.documents.find(d=>d.id===id)?.company.trim().toLocaleLowerCase("tr")===item.company.trim().toLocaleLowerCase("tr")))+
      select("Gerçekleşme türü","kind",strings(config.desk.receipts))+input("Belgedeki gerçekleşme referansı","reference","","text",true)+
      input("Tarih","date",todayISO(),"date",true)+input("Tutar","amount","","text",true)+area("Not","note")+'</div>'+
      check("Belgenin talebe ait olduğunu ve tutarı doğruladım","confirmed"),"Gerçekleşmeyi kaydet"):"");
}
async function openRecord(kind,id){
  if(kind==="service") return serviceDetail(id);
  await optionsRefresh();
  const d=await api("desk-detail",{kind,id}), item=d.item;
  const views={documents:docDetail,operations:operationDetail,missing:missingDetail,routing:routeDetail,returns:returnDetail};
  const endpoints={documents:"document",operations:"operation",missing:"missing",routing:"route-review",returns:"return"};
  openingModal(item.name||item.number||config.desk.kinds[kind]+(d.operation?" · "+d.operation.number:""),
    rowLinks(d,kind)+views[kind](item,d.operation)+histView(item));
  onForm("record-edit",async data=>{await api(endpoints[kind],{...data,id});await syncDesk();await openRecord(kind,id)});
  onForm("receipt-form",async data=>{await api("receipt",{...data,id});await syncDesk();await openRecord(kind,id)});
}
async function openPDF(id,name,download,page=1){
  if(download){saveBlob(await api("document-file",{id},true),name);return}
  $("pdf-top").innerHTML='<h2>'+esc(name)+'</h2><div class="actions"><button data-pdf="'+esc(id)+'" data-download-pdf="true" data-name="'+esc(name)+'">PDF indir</button></div>';
  const stage=$("pdf-stage");
  stage.innerHTML=empty("PDF sayfası hazırlanıyor…");
  if(!$("pdf-dialog").open) $("pdf-dialog").showModal();
  try{
    const result=await api("document-page",{id,page});
    if(!$("pdf-dialog").open) return;
    const pageButton=(n,label,disabled)=>'<button data-pdf="'+esc(id)+'" data-name="'+esc(name)+'" data-pdf-page="'+n+'"'+
      (disabled?' disabled':'')+'>'+label+'</button>';
    stage.innerHTML='<div class="actions">'+pageButton(result.page-1,"Önceki sayfa",result.page===1)+'<span>Sayfa '+result.page+
      ' / '+result.pages+'</span>'+pageButton(result.page+1,"Sonraki sayfa",result.page===result.pages)+'</div>'+
      '<img class="pdf-page" src="data:image/png;base64,'+esc(result.image)+'" alt="'+esc(name+" · Sayfa "+result.page)+'">';
  }catch(e){
    stage.innerHTML=notice(e.message,true);
  }
}


function reportValue(key,value){
  if(moneyFields.has(key)) return money(value);
  if(["date","due"].includes(key)) return displayDate(value);
  return value??"—";
}
function displayDeskReport(r){
  const totals=Object.entries(r.totals);
  const keys=["asked","accepted","realized","remaining","cash","offset","credit_note"];
  $("desk-report-view").innerHTML=deskHeading("Genel özet",list([["Rapor",r.label],["Kapsam",r.scope],["Veri",r.mode],["Üretim",r.at],
    ["Kayıt sayısı",r.rows.length],...Object.entries(r.filters).filter(([,v])=>v).map(([k,v])=>[config.desk.labels[k]||k,v])])+
    table([config.desk.labels[r.group],"Para birimi","Kayıt"],txt(r.counts))+
    (totals.length?table(["Para birimi",...keys.map(k=>config.desk.labels[k])],
      txt(totals.map(([currency,v])=>[currency,...keys.map(k=>money(v[k]))]))):""))+
    deskHeading("Rapor detayları",r.rows.length?table(r.columns.map(k=>config.desk.labels[k]),txt(r.rows.map(x=>r.columns.map(k=>reportValue(k,x[k])))))
      :empty("Seçili kapsamda kayıt yok."));
}
function currentDeskFilters(){
  const f=getForm("desk-report-form");
  const {area,group,...filters}=f;
  return {area,group,filters,columns:[...$("desk-columns").querySelectorAll("input:checked")].map(n=>n.value)};
}
function markDeskReportDirty(){
  deskReportArgs=null;
  for(const id of ["desk-download","desk-print"]) $(id).disabled=true;
  $("desk-report-view").innerHTML=empty("Raporu oluşturduğunuzda sonuçlar burada görünür.");
}
function deskColumnPicker(area,chosen){
  const available=config.desk.columns[area];
  const columns=new Set(chosen||available);
  $("desk-columns").innerHTML=available.map(k=>'<label class="check"><input type="checkbox" value="'+esc(k)+'"'+
    (columns.has(k)?" checked":"")+'>'+esc(config.desk.labels[k])+'</label>').join("");
}
function showReportHub(){
  const cards=[
    ["overview","İş yükü ve durum özeti","Modüllere, dönemlere ve takip durumlarına göre kayıt sayıları."],
    ["accounting","Muhasebe karşılaştırması","Kaydedilmiş kontrollerin grup farkları, bakiyeleri ve kaynak referansları."],
    ["documents","Belge envanteri","Belge türü, şirket, dönem ve inceleme durumuna göre arşiv listesi."],
    ["operations","Fiş ve işlem raporu","Kaynak durumu, yerel takip durumu, sorumlu ve hedef tarih."],
    ["missing","Eksik evrak raporu","Kimin yanıtının beklendiğini, hedef tarihleri ve bekleme günlerini görün."],
    ["returns","İade ve düzeltme raporu","Talep, kabul, gerçekleşme ve kalan tutarları para birimi bazında inceleyin."],
    ["routing","Yönlendirme raporu","Beklenen ve mevcut sorumlu, kural dayanağı ve inceleme kararı."],
    ["service","Hizmet gideri raporu","Teyitli kapanışlar üzerinden üretilen bulguları ve takip durumlarını görün."],
  ];
  $("report-hub").innerHTML='<div class="panel"><h2>Yönetici Etki ve Kurtarma Raporu</h2><p class="muted">ERP entegrasyonu olmadan; tespit edilen sızıntıları, geri alınan tutarları, tahsilat oranını, tekrarlayan riskli abonelikleri ve açık farkları tek Excel dosyasında yönetime veya denetime sunun.</p><div class="actions"><button class="primary" data-executive-xlsx>Yönetici raporunu indir (.xlsx)</button></div></div>'+
    '<div class="report-catalog">'+cards.map(([key,title,description])=>
    '<button class="report-card" '+(key==="accounting"?'data-go="report"':'data-report-area="'+key+'"')+'><strong>'+esc(title)+
    '</strong><span>'+esc(description)+'</span></button>').join("")+'</div>'+
    deskHeading("Kayıtlı rapor görünümleri",state.presets.length?
      table(["Görünüm","Rapor türü",""],state.presets.map(p=>[esc(p.name),
        esc(config.desk.report_types[p.filters.kind]||"Muhasebe karşılaştırması"),
        '<button data-open-preset="'+esc(p.id)+'">Görünümü aç</button>'])):empty("Bir raporun filtre ve sütun seçimlerini buradan tekrar açmak için rapor ayarını adlandırarak kaydedin."));
}
function reportGroups(area){
  return [...(area==="overview"?[["module","Modül"]]:[]),
    ["status","Durum"],["period","Dönem"],["title","Unvan"],["kind","Tür"],["company","Şirket"]];
}
function setupDeskReport(saved){
  if($("desk-report-form")&&!saved) return;
  const picked=saved?.area||"documents";
  const filters=saved?.filters||{};
  $("desk-reports").innerHTML=deskHeading("Rapor seçimi",'<div class="actions">'+jump("report-hub","Rapor merkezine dön")+jump("report","Bakiye ve fark raporları")+'</div>'+
    formOf("desk-report-form",'<div class="grid">'+select("Rapor türü","area",Object.entries(config.desk.report_types),picked)+
      input("Metinde ara","query",filters.query)+
      input("Şirket","company",filters.company)+input("Unvan / abonelik","title",filters.title)+input("Dönem","period",filters.period,"month")+
      input("Başlangıç","start",filters.start,"date")+input("Bitiş","end",filters.end,"date")+
      input("Belge / işlem türü","kind",filters.kind)+input("Takip durumu","status",filters.status)+
      select("Gruplama","group",reportGroups(picked),saved?.group||"status")+
      '</div><details><summary>Görünecek sütunlar</summary><div id="desk-columns" class="columns"></div></details>',"Raporu oluştur")+
      '<div class="actions"><button id="desk-download" data-desk-download disabled>Excel indir</button>'+
      '<button id="desk-print" data-desk-print disabled>Raporu yazdır</button><button data-save-preset="desk">Rapor ayarını kaydet</button></div>')+
    '<div id="desk-report-view"></div>';
  const form=$("desk-report-form");
  deskColumnPicker(picked,saved?.columns);
  form.elements.area.onchange=()=>{
    const next=form.elements.area.value;
    deskColumnPicker(next);
    form.elements.group.innerHTML=opt(reportGroups(next),next==="overview"?"module":"status");
    markDeskReportDirty();
  };
  form.oninput=markDeskReportDirty;
  onForm("desk-report-form",async()=>{
    const specification=currentDeskFilters();
    if(!specification.columns.length) throw Error("Rapor için en az bir sütun seçin.");
    const data=await api("desk-report",specification);
    deskReportArgs=specification;
    displayDeskReport(data);
    $("desk-download").disabled=$("desk-print").disabled=false;
  });
  markDeskReportDirty();
}
function showSettings(){
  $("settings").innerHTML=deskHeading("Kontrol ve rapor şablonları",'<div class="actions">'+jump("results","Kontrol geçmişi ve şablon kaydet")+
    jump("control","Şablonla yeni kontrol")+'</div>'+
    (state.templates.length?table(["Kontrol şablonu","Kaydedildi",""],state.templates.map(t=>[
      esc(t.name),esc(t.at),'<button data-open-template="'+esc(t.id)+'">Şablonu kullan</button>'
    ])):empty("Kayıtlı kontrol şablonu yok."))+
    (state.presets.length?table(["Rapor ayarı","Kaydedildi",""],state.presets.map(t=>[
      esc(t.name),esc(t.at),'<button data-open-preset="'+esc(t.id)+'">Ayarı uygula</button>'
    ])):empty("Kayıtlı rapor ayarı yok.")))+
    deskHeading("Yedek ve geri yükleme",'<p>Kayıtlar ve saklanan dosyalar tek bir yerel yedekte bulunur.</p><div class="actions"><button data-backup>Yedeği indir</button></div>'+
      '<details><summary>Yedekten geri yükle</summary>'+formOf("restore-form",'<label>Çalışma alanı yedeği<input type="file" name="file" accept=".json" required></label>'+
      check("Mevcut çalışma alanındaki kayıtların yerini bu yedeğin almasını onaylıyorum","confirmed"),"Yedeği geri yükle")+'</details>');
  onForm("restore-form",async body=>{
    if(!body.confirmed) throw Error("Mevcut çalışma alanının değiştirileceğini onaylayın.");
    if(body.file.size>250*1024*1024) throw Error("Yedek en fazla 250 MB olmalı.");
    let restored;
    try{restored=JSON.parse(await body.file.text())}catch{throw Error("Yedek JSON olarak okunamadı.")}
    await api("restore",{backup:restored,confirmed:true});
    await syncDesk();
    await loadRun("");
    if($("desk-report-form")) markDeskReportDirty();
    alertUser("Çalışma alanı yedekten geri yüklendi.");
  });
}
function savePreset(scope){
  const payload=scope==="desk"?{kind:currentDeskFilters().area,...currentDeskFilters()}:{
    kind:"accounting",...getForm("report-form"),columns:selectedColumns()
  };
  openingModal("Rapor ayarını kaydet",formOf("preset-form",input("Ayar adı","name","","text",true),"Kaydet"));
  onForm("preset-form",async ({name})=>{
    await api("desk-preset",{name,filters:payload});
    await refresh();$("record-dialog").close();alertUser("Rapor ayarı kaydedildi.");
  });
}
function openPreset(id){
  const saved=state.presets.find(t=>t.id===id)?.filters;
  if(!saved) return;
  if(saved.kind==="accounting"){
    switchPage("report");
    const form=$("report-form");
    for(const k of ["run","start","end","query","result","status","pivot"]) form.elements[k].value=saved[k]||"";
    setColumns(saved.columns);invalidateReport();
  }else{
    switchPage("desk-reports");
    setupDeskReport(saved);
  }
}

let servicePage=1, serviceQuery="";
function paintService(){
  const rows=serviceData.findings.filter(f=>[f.sub,f.description,f.status].join(" ").toLocaleLowerCase("tr").includes(serviceQuery.toLocaleLowerCase("tr")));
  const pages=Math.max(1,Math.ceil(rows.length/25));
  servicePage=Math.min(servicePage,pages);
  const slice=rows.slice((servicePage-1)*25,servicePage*25);
  $("service-results").innerHTML=(rows.length?table(["Abonelik","Hizmet dönemi","Gerekçe","Tutar","Düzeltme",""],slice.map(f=>[
    esc(f.sub),esc(displayDate(f.start)+" – "+displayDate(f.end)),esc(f.description),esc(f.amount==null?"Hesaplanamadı":money(f.amount)+" "+f.currency),
    f.case?itemButton("returns",f.case,"Talebi aç"):"—",itemButton("service",f.id)
  ])):empty("Bu kapsamda hizmet gideri bulgusu yok."))+pager({page:servicePage,total:rows.length,size:25},"service");
}
async function showService(){
  serviceData=await api("service-state",{});
  $("service").innerHTML=deskHeading("Kapanış sonrası ücretler",'<div class="actions"><button class="primary" data-service-upload>Kapanış, ücret veya hizmet listesi yükle</button></div>'+
    '<p class="muted">Kaynak olarak faturanın hizmet dönemi kullanılır. Kapanışı kesen dönem ve cihaz bedelleri manuel değerlendirilmeli.</p>'+
    '<label>Abonelik veya bulgu ara<input id="service-query" type="search" value="'+esc(serviceQuery)+'"></label><div id="service-results"></div>'+reportShortcut("service"))+
    (serviceData.files.some(x=>x.kind==="services")?deskHeading("Hizmet listesi kapsamı",formOf("service-scope",'<div class="grid">'+
      input("Kapsam başlangıcı","start",serviceData.scope?.start||"","date")+input("Kapsam bitişi","end",serviceData.scope?.end||"","date")+'</div>'+
      check("Liste bu tarih aralığındaki bütün abonelikleri kapsıyor","confirmed",!!serviceData.scope),"Kapsamı güncelle")):"")+
    deskHeading("Hizmet kaynakları",serviceData.files.length?table(["Dosya","Sayfa","Tür","Geçerli satır","Kontrol toplamı",""],serviceData.files.map(f=>[
      ...[f.file,f.sheet,({charges:"Ücret",closures:"Kapanış",services:"Hizmet listesi"})[f.kind],f.inserted,f.comparison].map(esc),
      '<button data-original="'+esc(f.hash)+'" data-name="'+esc(f.file)+'" data-service-source="true">Dosyayı indir</button>'
    ])):empty("Önce kapanış ve ayrıntılı ücret dosyalarını yükleyin."));
  paintService();
  $("service-query").oninput=()=>{serviceQuery=$("service-query").value;servicePage=1;paintService()};
  onForm("service-scope",async body=>{await api("service-scope",body);await showService()});
}
async function serviceDetail(id){
  serviceData=await api("service-state",{});
  await optionsRefresh();
  const f=serviceData.findings.find(x=>x.id===id);
  if(!f) throw Error("Hizmet bulgusu bulunamadı.");
  const sourceRef=r=>r?[r.source.file,r.source.sheet,"satır "+r.source.row].join(" / "):"—";
  openingModal(f.sub+" · hizmet gideri bulgusu",list([["Hizmet dönemi",displayDate(f.start)+" – "+displayDate(f.end)],
    ["Kapanış",displayDate(f.closed)],["Ücret türü",f.charge_type],["Değerlendirme",f.description],
    ["Eksik bilgiler",f.missing.join(", ")||"—"],["İncelemeye konu",f.amount==null?"Hesaplanamadı":money(f.amount)+" "+f.currency],
    ["Ücret kaynağı",sourceRef(f.row)],["Kapanış kaynağı",sourceRef(f.closure)],["Kapanış belge referansı",f.closure?.values.Belge||"—"],
    ["İnceleme kararı",f.status],["Karar gerekçesi",f.tracking.review_reason||"—"]])+
    '<div class="split"><div><h3>Ücret satırı</h3>'+list(Object.entries(f.row.values).map(([k,v])=>[k,typeof v==="number"?money(v):v]))+
    '</div><div><h3>Kapanış kaydı</h3>'+(f.closure?list(Object.entries(f.closure.values)):empty("Kapanış kanıtı yok."))+'</div></div>'+
    (f.evidence?'<div class="actions">'+itemButton("documents",f.evidence.id,f.evidence.name)+'</div>':"")+
    (f.closure?'<details><summary>Arşivden kapanış belgesi bağla</summary>'+formOf("service-evidence-form",
      select("Teyit belgesi","document",optionsFor("documents"),f.evidence?.id)+check("Bu PDF’nin kapanışa ait olduğunu doğruladım","confirmed"),
      "Kapanış belgesini bağla")+'</details>':"")+
    '<div class="actions">'+auditButton("service",f.id)+(f.case?itemButton("returns",f.case,"Düzeltme talebini aç"):
      f.amount&&f.status!=="Geçerli ücret"?'<button data-new="returns" data-service-case="'+esc(f.id)+
      '" data-title="'+esc(f.sub)+'" data-currency="'+esc(f.currency)+'" data-asked="'+esc(f.amount)+'">Düzeltme talebine bağla</button>':"")+'</div>'+
    (!f.case?'<details><summary>İnceleme kararı kaydet</summary>'+formOf("service-review-form",
      select("Karar","status",strings(["İncelemede","Ek bilgi bekleniyor","Geçerli ücret"]),f.status)+
      area("Kararın gerekçesi","reason",f.tracking.review_reason||""),"Kararı kaydet")+'</details>':""));
  onForm("service-evidence-form",async body=>{await api("service-evidence",{...body,id});await serviceDetail(id)});
  onForm("service-review-form",async body=>{await api("service-review",{...body,id});await syncDesk();await serviceDetail(id)});
}
function serviceUpload(){
  openingModal("Hizmet kaynağı yükle",formOf("service-file",'<div class="grid">'+select("Dosya türü","kind",
    [["closures","Kapanış kayıtları"],["charges","Ayrıntılı ücretler"],["services","Hizmet listesi"]])+
    '<label>Excel veya CSV<input type="file" name="file" accept=".xlsx,.csv" required></label></div>',"Önizle")+'<div id="service-preview"></div>');
  onForm("service-file",async body=>servicePreview({...await encode(body.file,10),kind:body.kind}));
}
const serviceHeaderAliases={
  "Abonelik":["abonelik","abone no","hat no","hizmet no","servis no","devre no","müşteri no"],
  "Fatura No":["fatura no","fatura numarası","belge no","belge numarası"],
  "Fatura Tarihi":["fatura tarihi","belge tarihi","tarih"],
  "Dönem Başlangıcı":["dönem başlangıcı","hizmet başlangıç","başlangıç tarihi","başlangıç"],
  "Dönem Bitişi":["dönem bitişi","hizmet bitiş","bitiş tarihi","bitiş"],
  "Ücret Türü":["ücret türü","kalem türü","hizmet türü","tür","açıklama türü"],
  "Tutar":["tutar","fatura tutarı","bedel","ücret"],
  "Para Birimi":["para birimi","döviz","pb","kur birimi"],
  "Vergi Hariç":["vergi hariç","matrah","net tutar","kdv hariç"],
  "KDV":["kdv","kdv tutarı"],
  "Diğer Vergiler":["diğer vergiler","öiv","özel iletişim vergisi"],
  "Toplam":["toplam","genel toplam","brüt tutar","kdv dahil"],
  "Kapanış Tarihi":["kapanış tarihi","iptal tarihi","sonlandırma tarihi","fesih tarihi"],
  "Teyit":["teyit","teyit durumu","onay durumu","durum"],
  "Belge":["belge","belge no","kanıt","referans","talep no"],
  "Sorumlu":["sorumlu","ilgili kişi","kullanıcı"],
  "Birim":["birim","departman","şube","lokasyon"],
  "Güncellik Tarihi":["güncellik tarihi","liste tarihi","kontrol tarihi","tarih"],
  "Açıklama":["açıklama","not","detay"]
};
function guessServiceColumn(header,field,used){
  const normH=s=>s.trim().toLocaleLowerCase("tr");
  const exact=header.findIndex((h,i)=>!used.has(i)&&normH(h)===normH(field));
  if(exact>=0) return exact;
  const aliases=serviceHeaderAliases[field]||[];
  return header.findIndex((h,i)=>!used.has(i)&&aliases.some(a=>normH(h)===a||normH(h).includes(a)));
}
async function servicePreview(body){
  const p=await api("service-preview",body);
  const fields=config.desk.service_fields[body.kind];
  const used=new Set();
  const matches=fields.map(field=>{const idx=guessServiceColumn(p.header,field,used);if(idx>=0) used.add(idx);return [field,idx]});
  $("service-preview").innerHTML=(p.duplicate?notice("Bu dosya ve sayfa daha önce aktarıldı.",true):"")+
    formOf("service-map",select("Çalışma sayfası","sheet",strings(p.pages),p.sheet)+
      table(["Satır",...p.header],txt(p.rows.map(r=>[r.number,...p.header.map((_,i)=>r.cells[i]??"")])) )+
      '<div class="grid">'+matches.map(([label,i])=>select(label+(config.desk.service_required[body.kind].includes(label)?" *":""),label,
        [["","Eşleme yok"],...p.header.map((h,j)=>[String(j),(j+1)+" · "+h])],String(i))).join("")+'</div>',"Satırları doğrula")+
      '<div id="service-validation"></div>';
  $("service-map").elements.sheet.onchange=action(e=>servicePreview({...body,sheet:e.target.value}));
  $("service-map").onchange=e=>{if(e.target.name!=="sheet") $("service-validation").innerHTML=""};
  onForm("service-map",async values=>{
    if(p.duplicate) throw Error("Aynı hizmet kaynak dosyası daha önce içe aktarıldı.");
    const mapping=Object.fromEntries(fields.filter(k=>values[k]!=="").map(k=>[k,Number(values[k])]));
    const request={...body,sheet:p.sheet,mapping};
    const result=await api("service-validate",request);
    $("service-validation").innerHTML=notice(result.valid+" geçerli · "+result.errors.length+" sorunlu · "+result.skipped.length+" özet satırı")+
      (result.errors.length?table(["Satır","Sorun"],txt(result.errors.map(r=>[r.number,r.error]))):"")+
      (result.valid?formOf("service-commit",exampleBox()+(result.errors.length?check("Yalnızca geçerli satırları aktar","allow_partial"):"")+
        (body.kind==="charges"?'<div class="grid">'+input("Karşılaştırılabilir kaynak toplamı","source_total")+input("Karşılaştırma kapsamı","scope")+'</div>'+
          check("Kaynak toplamı ve dosya aynı kapsamda","same_scope"):""),"İçe aktar"):"");
    onForm("service-commit",async values=>{
      await api("service-import",{...request,...values});
      $("record-dialog").close();await syncDesk();alertUser("Hizmet kaynağı içe aktarıldı.");
    });
  });
}

