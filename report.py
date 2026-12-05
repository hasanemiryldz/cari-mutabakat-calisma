from collections import Counter, defaultdict
from datetime import date
from io import BytesIO
import xlsxwriter

from control import MATCH, SINGLE, STATUSES
from file_reader import day
from sources import metadata, norm
from storage import now
from tracking import run_of, REPORT_FIELDS, DEFAULT

MONEY = {"a","b","delta"}


def reference(source, numbers):
    if not source or not numbers:
        return ""
    ranges=[]
    for n in sorted(set(numbers)):
        if ranges and n == ranges[-1][-1]+1:
            if len(ranges[-1])==1:
                ranges[-1].append(n)
            else:
                ranges[-1][1]=n
        else:
            ranges.append([n])
    points=", ".join(str(r[0]) if len(r)==1 else f"{r[0]}–{r[-1]}" for r in ranges)
    return f'{source["name"]} / {source["sheet"]} / satır {points}'


def report(state, filters):
    run=run_of(state,filters["run"])
    columns=list(dict.fromkeys(filters.get("columns",DEFAULT)))
    if not columns or any(k not in REPORT_FIELDS for k in columns):
        raise ValueError("En az bir geçerli rapor sütunu seçin.")
    group=filters.get("pivot","period")
    if group not in ("period","token","both"):
        raise ValueError("Geçerli pivot gruplaması seçin.")
    src_a=state["sources"][run["a"]]
    src_b=state["sources"].get(run["b"])
    start=day(filters["start"]) if filters.get("start") else ""
    end=day(filters["end"]) if filters.get("end") else "9999-12-31"
    if start>end:
        raise ValueError("Rapor tarihi başlangıcı bitişten sonra olamaz.")
    query=norm(filters.get("query"))
    counts=Counter()
    totals=defaultdict(Counter)
    pivots=defaultdict(Counter)
    rows=[]
    for row in run["results"]:
        track=state["follow"].get(row["id"],{})
        status=track.get("status",STATUSES[0] if row["result"] not in (MATCH,SINGLE) else "—")
        if (not start<=row["period"]<=end or (query and query not in norm(row["title"]+" "+row["token"]))
            or (filters.get("result") and filters["result"]!=row["result"])
            or (filters.get("status") and filters["status"]!=status)):
            continue
        rows.append({**row,"status":status,"note":track.get("note",""),"owner":track.get("owner",""),
                     "verification":track.get("verification",""),"source_a":reference(src_a,row["rows_a"]),
                     "source_b":reference(src_b,row["rows_b"])})
        counts[row["result"]]+=1
        # Balance snapshots across dates are not additive.
        period_key=row["period"] if run["measure"]=="balance" else ""
        pivot_key=(row["period"] if group in ("period","both") or period_key else "",
                   row["token"] if group in ("token","both") else "",row["currency"])
        for counter in (totals[(row["currency"],period_key)],pivots[pivot_key]):
            counter["groups"]+=1
            if row["delta"] is not None or row["result"]==SINGLE:
                for name in ("a","b","delta"):
                    counter[name]+=row[name] or 0
                counter["positive"]+=max(0,row["delta"] or 0)
                counter["negative"]+=min(0,row["delta"] or 0)
                counter["included"]+=1
            else:
                counter["excluded"]+=1
    def pack(index,labels):
        keys=("groups","included","excluded","a","b","delta","positive","negative")
        return [{**dict(zip(labels,index_key)),
                 **{k:(c[k] if c["included"] or k not in keys[3:] else None) for k in keys}}
                for index_key,c in sorted(index.items())]
    issues=[{"role":role.upper(),"number":r["number"],"error":r["error"]}
            for role in ("a","b") for r in run["issues_"+role]]
    return {"at":now(),"run":summary_info(run),"sources":[metadata(src) for src in (src_a,src_b) if src],
            "filters":{k:filters.get(k,"") for k in ("start","end","query","status","result","pivot")},
            "rows":rows,"counts":dict(counts),"issues":issues,"totals":pack(totals,("currency","period")),
            "pivot":pack(pivots,("period","token","currency")),"columns":columns}


def summary_info(run):
    return {k:run[k] for k in ("id","at","spec","blocks","measure","excluded_a","excluded_b","prior")}


def xlsx(data):
    buffer=BytesIO()
    with xlsxwriter.Workbook(buffer,{"strings_to_formulas":False,"strings_to_urls":False}) as book:
        overview=book.add_worksheet("Genel Özet")
        details=book.add_worksheet("Kontrol Detayları")
        band=book.add_format({"bold":True,"bg_color":"#143145","font_color":"#FFFFFF","text_wrap":True,"valign":"vcenter"})
        normal=book.add_format({"text_wrap":True,"valign":"top"})
        numeric=book.add_format({"num_format":"#,##0.00;[Red](#,##0.00)","valign":"top"})
        dt=book.add_format({"num_format":"dd.mm.yyyy"})
        def heading(sheet,names,r=0):
            sheet.write_row(r,0,names,band)
            sheet.set_row(r,30)
        def write(sheet,r,c,value,field=""):
            if value is None or value=="":
                return
            if field in MONEY|{"positive","negative"}:
                sheet.write_number(r,c,value/100,numeric)
            elif field=="period":
                sheet.write_datetime(r,c,date.fromisoformat(value),dt)
            elif isinstance(value,int):
                sheet.write_number(r,c,value)
            else:
                sheet.write_string(r,c,str(value)[:32767],normal)
        heading(overview,["Ölçüt","Değer"])
        overview.freeze_panes(1,0)
        overview.set_column(0,0,32)
        overview.set_column(1,1,57)
        overview.set_column(2,10,16)
        spec=data["run"]["spec"]
        scope=[("Veri",data["sources"][0]["mode"]),("Üretim",data["at"]),("Çalıştırma",data["run"]["id"]),
               ("Şirket",spec["company"]),("Kontrol başlangıcı",spec["start"]),("Kontrol bitişi",spec["end"]),
               ("Gruplama",spec["group"]),("Dönem biçimi",spec["bucket"]),("Para birimi",spec["currency"] or "Ayrı ayrı"),
               ("Tutar ölçüsü",data["run"]["measure"]),("Devir yaklaşımı",spec["opening"]),("İşaret",spec["sign"]),
               ("Vergi kapsamı",spec["tax_scope"] or "Belirtilmedi"),("Tolerans (alt birim)",spec["tolerance"]),
               ("Kontrol işlem durumları",", ".join(spec["statuses"]) or "Tümü"),
               ("Kapsam uyarıları"," ".join(data["run"]["blocks"]) or "—"),
               ("Sorunlu satır sayısı",len(data["issues"])),
               ("Rapor başlangıcı",data["filters"]["start"] or "Açık"),("Rapor bitişi",data["filters"]["end"] or "Açık"),
               ("Unvan/cari filtresi",data["filters"]["query"] or "Tümü"),("Sonuç filtresi",data["filters"]["result"] or "Tümü"),
               ("Takip filtresi",data["filters"]["status"] or "Tümü"),*data["counts"].items()]
        for i,source in enumerate(data["sources"]):
            role="ab"[i]
            scope.append((role.upper()+" kaynağı",f'{source["name"]} / {source["sheet"]} · {source["valid"]} geçerli · {len(source["excluded"])} özet · {data["run"]["excluded_"+role]} filtre dışında'))
            scope.append((role.upper()+" tarih kapsamı"," – ".join(spec["coverage"].get(role,[])) or "Belirtilmedi"))
        r=0
        for r,(label,value) in enumerate(scope,1):
            write(overview,r,0,label)
            write(overview,r,1,value)
            if len(str(value))>55:
                overview.set_row(r,min(105,15*(len(str(value))//52+1)))
        metrics=("groups","included","excluded","a","b","delta","positive","negative")
        for block,keys in ((data["totals"],("currency","period")),(data["pivot"],("period","token","currency"))):
            r+=2
            labels={"currency":"Para birimi","period":"Dönem bitişi","token":"Cari","a":"A kaynağı","b":"B kaynağı",
                    "delta":"Net fark","groups":"Grup","included":"Dahil","excluded":"Hesap dışı","positive":"Pozitif fark","negative":"Negatif fark"}
            heading(overview,[labels[k] for k in (*keys,*metrics)],r)
            for row in block:
                r+=1
                for c,k in enumerate((*keys,*metrics)):
                    write(overview,r,c,row[k],k)
        columns=data["columns"]
        heading(details,[REPORT_FIELDS[k] for k in columns])
        details.freeze_panes(1,0)
        for idx,k in enumerate(columns):
            details.set_column(idx,idx,45 if k.startswith("source") or k in {"reason","verification","note"} else 22)
        for r,row in enumerate(data["rows"],1):
            for c,k in enumerate(columns):
                write(details,r,c,row[k],k)
            lines=max((len(str(row[k] or ""))//(43 if k.startswith("source") or k in {"reason","verification","note"} else 20) for k in columns),default=0)
            details.set_row(r,min(120,max(27,15*(lines+1))))
        details.autofilter(0,0,max(1,len(data["rows"])),len(columns)-1)
        if data["issues"]:
            r=len(data["rows"])+3
            heading(details,["Kaynak","Satır","Veri kalitesi sorunu"],r)
            details.set_column(2,2,42)
            for issue in data["issues"]:
                r+=1
                for c,k in enumerate(("role","number","error")):
                    write(details,r,c,issue[k])
                details.set_row(r,36)
    return buffer.getvalue()

