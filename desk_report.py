"""The same filtered record projection drives lists, summary exports and print views."""
from collections import Counter, defaultdict
from datetime import date, timedelta
from io import BytesIO
import re
import xlsxwriter

from file_reader import day
from sources import norm
from storage import now
from workspace import KINDS, desk, public, return_view, workspace_mode

NAME={"name":"Kayıt","company":"Şirket","title":"Unvan/Abonelik","kind":"Tür","period":"Dönem","date":"Tarih","status":"Takip durumu",
      "module":"Modül","start":"Başlangıç","end":"Bitiş",
      "number":"Belge/fiş numarası","owner":"Sorumlu","due":"Hedef tarih","source":"Kaynak","note":"Açıklama",
      "contact":"Beklenen kişi","days":"Bekleme günü","expected":"Beklenen sorumlu","actual":"Mevcut sorumlu","basis":"Kural gerekçesi",
      "source_status":"Kaynak durumu","currency":"Para birimi","asked":"Talep","accepted":"Kabul","realized":"Gerçekleşen",
      "remaining":"Kalan","cash":"Nakit iade","offset":"Fatura indirimi","credit_note":"İade faturası",
      "net":"Vergi hariç","vat":"KDV","other_tax":"Diğer vergiler","gross":"Kaynak toplamı","operation_number":"İlişkili işlem"}
COMMON=["name","company","title","kind","period","date","status","source","note"]
COLUMNS={
    "documents":COMMON+["number","operation_number"],
    "operations":COMMON+["number","owner","due","source_status"],
    "missing":COMMON+["contact","due","days","operation_number"],
    "returns":COMMON+["currency","asked","accepted","realized","remaining","cash","offset","credit_note","net","vat","other_tax","gross","due","operation_number"],
    "routing":COMMON+["actual","expected","basis","operation_number"],
    "service":COMMON+["currency","asked"],
    "overview":["module","name","company","title","kind","period","date","status","source","note"],
}
REPORT_TYPES={"overview":"İş yükü ve durum özeti",**KINDS}
MONEY={"asked","accepted","realized","remaining","cash","offset","credit_note","net","vat","other_tax","gross"}
TOTALS=["asked","accepted","realized","remaining","cash","offset","credit_note"]
MONTHS="ocak şubat mart nisan mayıs haziran temmuz ağustos eylül ekim kasım aralık".split()
OPEN={"documents":{"İncelenecek","Eksik bilgi"},"operations":{"İşlenmeyi bekliyor","Belge/bilgi bekliyor","Onay bekliyor","Düzeltme bekliyor"},
      "missing":{"Belge bekleniyor"},"returns":{"Yanıt bekleniyor","Kısmi gerçekleşme","Gerçekleşme bekleniyor"},"routing":{"İncelenecek"}}


def projection(state,kind):
    data=desk(state)
    if kind=="service":
        from service.api import view
        return [{"id":f["id"],"area":kind,"name":f["sub"],"company":data["returns"][f["case"]]["company"] if f["case"] else "",
                 "title":f["sub"],"date":f["start"] or "","period":(f["start"] or "")[:7],"kind":f["check"],
                 "currency":f["currency"],"asked":f["amount"],"status":return_view(data["returns"][f["case"]])["status"] if f["case"] else
                 ("İncelenecek" if f["status"]=="Yeni" else f["status"]),
                 "source":f'{f["row"]["source"]["file"]} / {f["row"]["source"]["sheet"]} / satır {f["row"]["source"]["row"]}',
                 "note":f["description"]} for f in view(state)["findings"]]
    rows=[]
    for original in data[kind].values():
        item=return_view(original) if kind=="returns" else public(original)
        op=data["operations"].get(item.get("operation"),{})
        refs=item.get("refs",[]) or op.get("refs",[])
        names=[f'{v["name"]} / {v["sheet"]} / satır {v["row"]}' for v in refs]
        row={**item,"area":kind,"company":item.get("company") or op.get("company",""),
             "title":item.get("title") or op.get("title",""),"kind":item.get("kind") or ("Yönlendirme" if kind=="routing" else "Düzeltme"),
             "name":item.get("name") or item.get("number") or op.get("number") or item.get("title") or "Kayıt",
             "operation_number":op.get("number",""),"source":item.get("name") or item.get("source_ref") or ", ".join(names),
             "date":item.get("date") or op.get("date") or item["at"][:10],"period":item.get("period") or op.get("period") or item["at"][:7]}
        if kind=="returns" and item["receipts"]:
            filenames=[data["documents"][r["document"]]["name"] for r in item["receipts"]]
            row["source"]=" · ".join([x for x in [row["source"],*filenames] if x])
        if kind=="missing":
            end=date.fromisoformat(item["history"][-1]["at"][:10]) if item["status"]=="Kapandı" else date.today()
            row["days"]=max(0,(end-date.fromisoformat(row["date"])).days)
            if item.get("document"):
                row["source"]=data["documents"][item["document"]]["name"]
        if kind=="documents":
            row["note"]=item["review_note"] or item["note"]
        rows.append({k:row.get(k) for k in [*COLUMNS[kind],"id","area","at","operation"]})
    return rows


def filter_records(rows,filters,query=None):
    start=day(filters["start"]) if filters.get("start") else ""
    end=day(filters["end"]) if filters.get("end") else ""
    if start and end and start>end:
        raise ValueError("Tarih aralığı ters.")
    period=str(filters.get("period") or "")
    if period and not re.fullmatch(r"\d{4}-(?:0[1-9]|1[0-2])",period):
        raise ValueError("Dönemi YYYY-AA olarak girin.")
    needle=norm(filters.get("query")) if query is None else query
    return [row for row in rows if
        (not start or (row.get("date") and row["date"]>=start)) and (not end or (row.get("date") and row["date"]<=end))
        and (not period or row["period"]==period)
        and (not filters.get("company") or norm(row["company"])==norm(filters["company"]))
        and (not filters.get("title") or norm(filters["title"]) in norm(row["title"]))
        and all(not filters.get(k) or norm(row.get(k))==norm(filters[k]) for k in ("kind","status"))
        and (not needle or all(word in norm(" ".join(str(row.get(k) or "") for k in ("name","kind","title","note","number","source","status","company"))) for word in needle.split()))]


def paginate(rows,body):
    page=max(1,int(body.get("page") or 1))
    size=25
    total=len(rows)
    page=min(page,max(1,(total+size-1)//size))
    return {"page":page,"size":size,"total":total,"rows":rows[(page-1)*size:page*size]}


def list_records(state,body):
    kind=body.get("area")
    if kind not in KINDS:
        raise ValueError("Liste türü bulunamadı.")
    rows=filter_records(projection(state,kind),body)
    if body.get("queue")=="open":
        rows=[r for r in rows if r["status"] in OPEN.get(kind,{"İncelenecek"})]
    if body.get("queue")=="due":
        limit=(date.today()+timedelta(days=7)).isoformat()
        rows=[r for r in rows if r.get("due") and r["due"]<=limit and r["status"] in OPEN.get(kind,set())]
        rows.sort(key=lambda r:r["due"])
    else:
        rows.sort(key=lambda r:r.get("at") or r["date"],reverse=True)
    return paginate(rows,body)


def search(state,body):
    q=norm(body.get("query"))
    if re.search(r"\b(nedir|ne demek|oranı|son tarih|mevzuat)\b",q):
        return {**paginate([],body),"scope":"Genel bilgi sorgusu · doğrulanmış mevzuat içeriği yok. Belge aramak için kategori, şirket ve dönem seçin."}
    search_filters={k:body.get(k) for k in ("company","period","title")}
    areas=list(KINDS)
    terms=[]
    category=re.search(r"\bkdv[\s-]*([12])\b",q)
    if category:
        areas=["documents"]
        search_filters["kind"]="KDV-"+category.group(1)
        terms.append(search_filters["kind"])
        q=q[:category.start()]+q[category.end():]
    month=next((m for m in MONTHS if re.search(r"\b"+m+r"\b",q)),None)
    month_number=MONTHS.index(month)+1 if month and not search_filters["period"] else None
    if month:
        q=re.sub(r"\b"+month+r"\b","",q)
        if month_number:
            terms.append(month.capitalize()+" · tüm yıllar")
    this_month="bu ay" in q
    if this_month:
        search_filters["period"]=search_filters["period"] or date.today().isoformat()[:7]
        q=q.replace("bu ay","")
    if "eksik belge" in q or "eksik evrak" in q:
        areas=["missing"]
        search_filters["status"]="Belge bekleniyor"
        q=re.sub(r"eksik (belgeler?|evrak(?:lar)?)","",q)
    returns_pending=False
    if "bekleyen iade" in q:
        areas=["returns"]
        returns_pending=True
        q=re.sub(r"bekleyen iadeler?","",q)
    processed=False
    if "işlenen fiş" in q:
        areas=["operations"]
        search_filters["kind"]="Fiş"
        processed=True
        q=re.sub(r"işlenen fiş(?:ler)?","",q)
    if "faturalar" in q or re.search(r"\bfatura\b",q):
        areas=["documents"]
        search_filters["kind"]="Fatura"
        q=re.sub(r"\b(?:firmasının|şirketinin|faturaları|faturalar|fatura)\b"," ",q)
    q=re.sub(r"\b(?:getir|listele|göster|şirketimin|belgelerini|belgeler)\b"," ",q).strip()
    if body.get("area"):
        if body["area"] not in KINDS:
            raise ValueError("Arama alanı bulunamadı.")
        areas=[x for x in areas if x==body["area"]]
    rows=[]
    for area in areas:
        rows.extend(filter_records(projection(state,area),search_filters,q))
    if month_number:
        rows=[r for r in rows if (r["period"] or "").endswith(f"-{month_number:02}")]
    if returns_pending:
        rows=[r for r in rows if r["status"] in OPEN["returns"]]
    if processed:
        rows=[r for r in rows if norm(r["source_status"]) in {"işlendi","işlenen","tamamlandı","kaydı mevcut"} or r["status"] in {"Kaydı mevcut","Tamamlandı"}]
    rows.sort(key=lambda r:r.get("at") or r["date"],reverse=True)
    terms+=[search_filters.get("company") or "kayıtlı tüm şirketler",search_filters.get("period") or "dönem filtresi yok"]
    return {**paginate(rows,body),"scope":" · ".join(terms)}


def open_findings(state):
    """Her bağımsız dönem için son çalıştırmanın açık fark satırları."""
    from control import MATCH,SINGLE
    last_runs={}
    for run in state["runs"].values():
        spec=run.get("spec",{})
        last_runs[(run["lineage"],spec.get("start"),spec.get("end"))]=run
    return [(run,row) for run in reversed(list(last_runs.values())) for row in run["results"]
            if row["result"] not in (MATCH,SINGLE) and state["follow"].get(row["id"],{}).get("status")!="Açıklandı veya kapatıldı"]


def impact(state,active,findings=None):
    """Aday tutarı, belgeli gerçekleşmeyi ve ekonomik tahsilatı ayrı göster."""
    from service.api import view
    keys=("found","unclaimed","asked","awaiting","accepted","reduced","collectible","realized","settled",
          "credit_note","open_difference")
    money=defaultdict(lambda:dict.fromkeys(keys,0))
    for r in projection(state,"returns"):
        m=money[r["currency"]]
        m["asked"]+=r["asked"]
        m["realized"]+=r["realized"]
        m["settled"]+=r["cash"]+r["offset"]
        m["credit_note"]+=r["credit_note"]
        if r["accepted"] is None:
            m["awaiting"]+=r["asked"]
        else:
            m["accepted"]+=r["accepted"]
            m["reduced"]+=max(0,r["asked"]-r["accepted"])
            m["collectible"]+=r["remaining"]
    for f in view(state)["findings"] if findings is None else findings:
        if f["amount"] is not None and f["status"]!="Geçerli ücret":
            money[f["currency"]]["found"]+=f["amount"]
            if not f["case"]:
                money[f["currency"]]["unclaimed"]+=f["amount"]
    for _,row in open_findings(state):
        if row["delta"] is not None:
            money[row["currency"]]["open_difference"]+=abs(row["delta"])
    for m in money.values():
        if m["asked"]:
            whole, remainder = divmod(100*m["settled"],m["asked"])
            m["rate"]=whole+int(2*remainder>=m["asked"])
        else:
            m["rate"]=None
    today=date.today().isoformat()
    waiting=[r["days"] for r in active["missing"]]
    verified=sum(str(t.get("verification","")).startswith("Sonraki veride farkın kapandığı") for t in state["follow"].values())
    return {"money":dict(sorted(money.items())),
            "process":{"overdue":sum(1 for kind in ("operations","missing","returns") for r in active[kind] if r.get("due") and r["due"]<today),
                       "missing_open":len(waiting),"missing_avg_days":round(sum(waiting)/len(waiting)) if waiting else None,
                       "verified_corrections":verified}}


def daily_actions(state,active,findings=None):
    """Bugün yapılacak işleri öncelik sırasıyla çıkarır: gecikmiş işler, talep açılmamış sızıntılar, yaklaşan vadeler."""
    from service.api import view
    today=date.today()
    today_iso=today.isoformat()
    limit=(today+timedelta(days=7)).isoformat()
    items=[]
    for kind in ("operations","missing","returns"):
        for r in active[kind]:
            if r.get("due") and r["due"]<today_iso:
                days=(today-date.fromisoformat(r["due"])).days
                items.append({"priority":"overdue","badge":f"{days} gün gecikti","area":kind,"id":r["id"],
                              "title":f'{r["name"]} · {r["title"]}',"detail":f'{KINDS[kind]} · {r["status"]} · Hedef: {r["due"]}',
                              "action":"open"})
    for f in view(state)["findings"] if findings is None else findings:
        if f["amount"] is not None and not f["case"] and f["status"]!="Geçerli ücret":
            items.append({"priority":"unclaimed","badge":"Talep açılmadı","area":"service","id":f["id"],
                          "title":f'Abonelik {f["sub"]} · {f["description"]}',
                          "detail":f'Hizmet dönemi: {f["start"]} – {f["end"]}',
                          "amount":f["amount"],"currency":f["currency"],"sub":f["sub"],"action":"claim"})
    for kind in ("operations","missing","returns"):
        for r in active[kind]:
            if r.get("due") and today_iso<=r["due"]<=limit:
                items.append({"priority":"due","badge":"Vadesi yaklaşıyor","area":kind,"id":r["id"],
                              "title":f'{r["name"]} · {r["title"]}',"detail":f'{KINDS[kind]} · {r["status"]} · Hedef: {r["due"]}',
                              "action":"open"})
    return items[:12]


def daily(state):
    from pilot import measurement_report, recurring
    from service.api import view
    service_findings=view(state)["findings"]
    active={}
    for kind in OPEN:
        active[kind]=[r for r in projection(state,kind) if r["status"] in OPEN[kind]]
    limit=(date.today()+timedelta(days=7)).isoformat()
    due=sorted([r for kind in ("operations","missing","returns") for r in active[kind] if r.get("due") and r["due"]<=limit],
               key=lambda r:r["due"])
    runs=list(state["runs"].values())
    findings=[{"run":run["id"],"result":row["id"],"title":row["title"],"period":row["period"],"status":row["result"]}
              for run,row in open_findings(state)]
    source=[{"name":d["name"],"at":d["at"],"area":"documents","id":d["id"]} for d in desk(state)["documents"].values()]
    source+=[{"name":s["name"],"at":s["at"],"area":"sources","id":s["id"]} for s in state["sources"].values()]
    source+=[{"name":s["file"],"at":s["at"],"area":"service","id":s["hash"]} for s in state.get("service",{}).get("files",[])]
    source.sort(key=lambda r:r["at"],reverse=True)
    awaiting=sum(r["status"]=="Yanıt bekleniyor" for r in active["returns"])
    return {"counts":{**{k:len(v) for k,v in active.items()},"findings":len(findings),"due":len(due),"awaiting":awaiting},
            "impact":impact(state,active,service_findings),"actions":daily_actions(state,active,service_findings),
            "recurring":recurring(state,service_findings),"measurements":measurement_report(state),
            "findings":findings[:12],"due":due[:12],"sources":source[:7],"runs":[{"id":r["id"],"start":r["spec"]["start"],"end":r["spec"]["end"],
            "company":r["spec"]["company"],"at":r["at"]} for r in list(reversed(runs))[:7]],"mode":workspace_mode(state)}


def report(state,body):
    area=body.get("area")
    if area not in REPORT_TYPES:
        raise ValueError("Rapor türü seçin.")
    columns=list(dict.fromkeys(body.get("columns") or COLUMNS[area]))
    if any(k not in COLUMNS[area] for k in columns):
        raise ValueError("Bu rapor için desteklenen sütunları seçin.")
    group=body.get("group") or "status"
    if group not in ("status","period","title","kind","company","module") or (group=="module" and area!="overview"):
        raise ValueError("Geçerli bir gruplama seçin.")
    filters=body.get("filters",{})
    if area=="overview":
        rows=[]
        for kind,label in KINDS.items():
            for record in filter_records(projection(state,kind),filters):
                rows.append({k:record.get(k) for k in COLUMNS["overview"] if k!="module"}|{"module":label,"id":record["id"],"area":kind})
        rows.sort(key=lambda r:(r["module"],r["date"] or "",r["name"] or ""))
        scope="Belge, işlem, evrak talebi, iade, yönlendirme ve hizmet bulgusu kayıtları ayrı sayılır. Parasal toplam üretilmez. Şirketi belirlenmeyen kayıtlar şirket filtresinin dışında kalır."
    else:
        rows=filter_records(projection(state,area),filters)
        scope=("Yerel kayıtlar · Belge kataloğu ve uygulama içi takip. Resmî vergi borcu hesaplanmaz." if area=="documents"
               else "Yerel kayıtlar · Seçili filtreler ve mevcut uygulama geçmişi")
    counts=Counter((r.get(group) or "Belirtilmedi",r.get("currency") or "") for r in rows)
    totals=defaultdict(Counter)
    for r in rows:
        if r.get("currency"):
            for k in TOTALS:
                if r.get(k) is not None:
                    totals[r["currency"]][k]+=r[k]
    return {"at":now(),"mode":workspace_mode(state) or "Veri yok","area":area,"label":REPORT_TYPES[area],
            "columns":columns,"filters":filters,"group":group,"rows":rows,"counts":[[g,c,n] for (g,c),n in sorted(counts.items())],
            "totals":dict(totals),"scope":scope}


def workbook(data):
    output=BytesIO()
    with xlsxwriter.Workbook(output,{"strings_to_formulas":False,"strings_to_urls":False}) as book:
        summary=book.add_worksheet("Genel Özet")
        details=book.add_worksheet("Detaylar")
        banner=book.add_format({"bold":True,"bg_color":"#143145","font_color":"#FFFFFF","text_wrap":True,"valign":"vcenter"})
        display=book.add_format({"text_wrap":True,"valign":"top"})
        cash=book.add_format({"num_format":"#,##0.00;[Red](#,##0.00)","valign":"top"})
        date_style=book.add_format({"num_format":"dd.mm.yyyy","valign":"top"})
        def write(sheet,r,c,value,field=""):
            if value is None or value=="":
                return
            if field in MONEY:
                sheet.write_number(r,c,value/100,cash)
            elif field in ("date","due"):
                sheet.write_datetime(r,c,date.fromisoformat(value),date_style)
            elif type(value) is int:
                sheet.write_number(r,c,value)
            else:
                sheet.write_string(r,c,str(value)[:32767],display)
        def header(sheet,r,texts):
            sheet.write_row(r,0,texts,banner)
            sheet.set_row(r,28)
        summary.set_column(0,0,28)
        summary.set_column(1,1,63)
        summary.set_column(2,8,19)
        summary.freeze_panes(1,0)
        header(summary,0,["Rapor","Genel özet"])
        metadata=[("Rapor",data["label"]),("Veri",data["mode"]),("Üretim",data["at"]),("Kapsam",data["scope"]),
                  ("Kayıt sayısı",len(data["rows"]))]+[(NAME.get(k,k),v) for k,v in data["filters"].items() if v]
        for r,(k,v) in enumerate(metadata,1):
            write(summary,r,0,k)
            write(summary,r,1,v)
            if len(str(v))>60:
                summary.set_row(r,36)
        r=len(metadata)+2
        header(summary,r,[NAME.get(data["group"],"Grup"),"Para birimi","Kayıt sayısı"])
        for group,currency,count in data["counts"]:
            r+=1
            for c,v in enumerate((group,currency,count)):
                write(summary,r,c,v)
        if data["totals"]:
            r+=2
            header(summary,r,["Para birimi",*[NAME[k] for k in TOTALS]])
            for currency,values in sorted(data["totals"].items()):
                r+=1
                write(summary,r,0,currency)
                for c,k in enumerate(TOTALS,1):
                    write(summary,r,c,values.get(k),k)
        cols=data["columns"]
        header(details,0,[NAME[k] for k in cols])
        details.freeze_panes(1,0)
        for c,k in enumerate(cols):
            details.set_column(c,c,47 if k in ("source","note","basis") else 22)
        for r,row in enumerate(data["rows"],1):
            lines=max((len(str(row.get(k) or ""))//(43 if k in ("source","note","basis") else 19) for k in cols),default=0)
            details.set_row(r,max(25,min(115,(lines+1)*16)))
            for c,k in enumerate(cols):
                write(details,r,c,row.get(k),k)
        details.autofilter(0,0,max(1,len(data["rows"])),len(cols)-1)
    return output.getvalue()


def executive_report(state):
    """Yönetici ve denetim sunumu için tek dosyada etki, tekrarlayan risk, aksiyon ve açık tutar özeti."""
    overview=daily(state)
    open_returns=[r for r in projection(state,"returns") if r["status"] in OPEN["returns"]]
    open_returns.sort(key=lambda r:(r.get("due") or "9999-12-31",-(r.get("remaining") or r.get("asked") or 0)))
    accounting_diffs=[{"company":run["spec"]["company"],"period":row["period"],"title":row["title"],
                       "result":row["result"],"currency":row["currency"],"delta":row["delta"],
                       "status":state["follow"].get(row["id"],{}).get("status","İncelenecek")}
                      for run,row in open_findings(state)]
    return {"at":now(),"mode":overview["mode"] or "Veri yok",
            "scope":"Yerel çalışma alanındaki kayıtlı verilerden üretilen yönetici kurtarma ve risk özeti. Kurgusal ve gerçek veriler ayrı tutulur.",
            "impact":overview["impact"],"counts":overview["counts"],"actions":overview["actions"],
            "recurring":overview["recurring"],"measurements":overview["measurements"],
            "open_returns":open_returns,"accounting_diffs":accounting_diffs}


def executive_workbook(data):
    output=BytesIO()
    with xlsxwriter.Workbook(output,{"strings_to_formulas":False,"strings_to_urls":False}) as book:
        summary=book.add_worksheet("Yönetici Özeti")
        risks=book.add_worksheet("Aksiyon ve Riskler")
        open_sheet=book.add_worksheet("Açık Tutarlar")
        banner=book.add_format({"bold":True,"bg_color":"#143145","font_color":"#FFFFFF","text_wrap":True,"valign":"vcenter"})
        sub=book.add_format({"bold":True,"bg_color":"#E3F0EB","font_color":"#143145","valign":"vcenter"})
        display=book.add_format({"text_wrap":True,"valign":"top"})
        cash=book.add_format({"num_format":"#,##0.00;[Red](#,##0.00)","valign":"top"})
        pct=book.add_format({"num_format":"0\"%\"","valign":"top"})
        date_style=book.add_format({"num_format":"dd.mm.yyyy","valign":"top"})

        def header(sheet,r,texts):
            sheet.write_row(r,0,texts,banner)
            sheet.set_row(r,28)

        def write(sheet,r,c,value,fmt=None):
            if value is None or value=="":
                return
            if fmt=="money":
                sheet.write_number(r,c,value/100,cash)
            elif fmt=="pct":
                sheet.write_number(r,c,value,pct)
            elif fmt=="date":
                sheet.write_datetime(r,c,date.fromisoformat(value),date_style)
            elif type(value) is int:
                sheet.write_number(r,c,value)
            else:
                sheet.write_string(r,c,str(value)[:32767],display)

        # Sekme 1: Yönetici Özeti
        summary.freeze_panes(1,0)
        summary.set_column(0,0,30)
        summary.set_column(1,1,52)
        summary.set_column(2,9,18)
        header(summary,0,["Yönetici Etki ve Kurtarma Raporu","Değer"])
        meta=[("Veri kapsamı",data["mode"]),("Üretim zamanı",data["at"]),("Açıklama",data["scope"]),
              ("Açık işlem",data["counts"]["operations"]),("Açık eksik evrak",data["counts"]["missing"]),
              ("Açık iade talebi",data["counts"]["returns"]),("İnceleme bekleyen muhasebe farkı",data["counts"]["findings"]),
              ("Hedef tarihi geçmiş açık iş",data["impact"]["process"]["overdue"]),
              ("Açık evrakta ortalama bekleme (gün)",data["impact"]["process"]["missing_avg_days"]),
              ("Sonraki veriyle doğrulanan düzeltme",data["impact"]["process"]["verified_corrections"]),
              ("Ölçülen zaman tasarrufu (saniye)",data["measurements"]["delta_seconds"])]
        for r,(k,v) in enumerate(meta,1):
            write(summary,r,0,k)
            write(summary,r,1,v)
        r=len(meta)+2
        summary.write(r,0,"Para Birimi Bazında Kurtarma Hunisi",sub)
        r+=1
        header(summary,r,["Para birimi","Tespit edilen","Talep edilmemiş","Talep edilen","Kabul edilen",
                          "Ekonomik tahsilat","İade faturası","Kalan alacak","Tahsilat oranı","Açık muhasebe farkı"])
        for cur,m in sorted(data["impact"]["money"].items()):
            r+=1
            vals=[(cur,None),(m["found"],"money"),(m["unclaimed"],"money"),(m["asked"],"money"),(m["accepted"],"money"),
                  (m["settled"],"money"),(m["credit_note"],"money"),(m["collectible"],"money"),(m["rate"],"pct"),(m["open_difference"],"money")]
            for c,(v,fmt) in enumerate(vals):
                write(summary,r,c,v,fmt)

        # Sekme 2: Aksiyon ve Riskler
        risks.freeze_panes(1,0)
        risks.set_column(0,0,20)
        risks.set_column(1,1,42)
        risks.set_column(2,2,42)
        risks.set_column(3,5,18)
        header(risks,0,["Öncelik","Kayıt","Ayrıntı","Tutar","Para birimi"])
        for r,item in enumerate(data["actions"],1):
            write(risks,r,0,item["badge"])
            write(risks,r,1,item["title"])
            write(risks,r,2,item["detail"])
            write(risks,r,3,item.get("amount"),"money")
            write(risks,r,4,item.get("currency",""))
        r=max(2,len(data["actions"])+3)
        risks.write(r,0,"Birden Fazla Ayda Tekrarlayan Sızıntılar",sub)
        r+=1
        header(risks,r,["Abonelik","Kapanış tarihi","Aylar","Toplam tutar","Talep edilmemiş","Para birimi"])
        for item in data["recurring"]:
            r+=1
            write(risks,r,0,item["sub"])
            write(risks,r,1,item["closed"],"date")
            write(risks,r,2,", ".join(item["months"]))
            write(risks,r,3,item["amount"],"money")
            write(risks,r,4,item["unclaimed"],"money")
            write(risks,r,5,item["currency"])

        # Sekme 3: Açık Tutarlar
        open_sheet.freeze_panes(1,0)
        open_sheet.set_column(0,2,24)
        open_sheet.set_column(3,8,16)
        header(open_sheet,0,["Şirket","Unvan / Abonelik","Durum","Para birimi","Talep","Kabul","Gerçekleşen","Kalan","Hedef tarih"])
        for r,item in enumerate(data["open_returns"],1):
            for c,(v,fmt) in enumerate([(item["company"],None),(item["title"],None),(item["status"],None),
                                        (item["currency"],None),(item["asked"],"money"),(item["accepted"],"money"),
                                        (item["realized"],"money"),(item["remaining"],"money"),(item.get("due"),"date")]):
                write(open_sheet,r,c,v,fmt)
        r=max(2,len(data["open_returns"])+3)
        open_sheet.write(r,0,"Açık Muhasebe Mutabakat Farkları",sub)
        r+=1
        header(open_sheet,r,["Şirket","Dönem bitişi","Unvan","Kontrol sonucu","Para birimi","Fark (A − B)","Takip durumu"])
        for item in data["accounting_diffs"]:
            r+=1
            for c,(v,fmt) in enumerate([(item["company"],None),(item["period"],"date"),(item["title"],None),
                                        (item["result"],None),(item["currency"],None),(item["delta"],"money"),(item["status"],None)]):
                write(open_sheet,r,c,v,fmt)
    return output.getvalue()

