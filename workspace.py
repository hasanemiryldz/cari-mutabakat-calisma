"""Local records that connect documents, operations, control findings and follow-up."""
import base64
from collections import defaultdict
import hashlib
import json
import re
from uuid import uuid4

from file_reader import day, money
from sources import norm
from storage import key, now

DOC_TYPES=["Fatura","Fiş belgesi","KDV-1","KDV-2","Tahakkuk","Ödeme belgesi","Mahsup belgesi","İade/düzeltme belgesi","Diğer"]
OP_TYPES=["Fiş","Fatura","Ödeme","İade","Diğer"]
OP_STATES=["İşlenmeyi bekliyor","Kaydı mevcut","Belge/bilgi bekliyor","Onay bekliyor","Düzeltme bekliyor","Tamamlandı"]
DOC_STATES=["İncelenecek","Eksik bilgi","İşleme uygun"]
ROUTE_STATES=["İncelenecek","Yeniden yönlendirme önerildi","Kapatma incelemesi önerildi","Açıklandı"]
RECEIPTS=["İade faturası","Sonraki faturadan düşüm","Nakit iade"]
KINDS={"documents":"Belge envanteri","operations":"İşlem ve fişler","missing":"Eksik evrak",
       "returns":"İade ve düzeltmeler","routing":"Yönlendirme incelemesi","service":"Hizmet gideri bulguları"}
KEYS=("documents","operations","missing","returns","rules","routing","presets","measurements")


def desk(state):
    result=state.setdefault("desk",{})
    for field in KEYS:
        result.setdefault(field,{})
    return result


def get(data,collection,identifier):
    item=data[collection].get(identifier)
    if not item:
        raise ValueError("İlişkili kayıt bulunamadı.")
    return item


def text(body,key,required=False,maxlen=2000):
    value=str(body.get(key) or "").strip()
    if (required and not value) or len(value)>maxlen:
        raise ValueError(f"{LABELS.get(key,key)} alanını kontrol edin.")
    return value


LABELS={"company":"Şirket","kind":"Tür","number":"Numara","title":"Unvan","note":"Not","expected":"Beklenen sorumlu",
        "contact":"Belgeyi beklediğiniz kişi","name":"Ad","reason":"Gerekçe","reference":"Düzeltme referansı"}


def choice(body,key,values):
    value=text(body,key,True)
    if value not in values:
        raise ValueError(f"{LABELS.get(key,key)} için geçerli bir seçenek seçin.")
    return value


def optional_day(body,key):
    return day(body[key]) if body.get(key) else ""


def period(body, fallback):
    result=str(body.get("period") or fallback[:7])
    if result and not re.fullmatch(r"\d{4}-(?:0[1-9]|1[0-2])",result):
        raise ValueError("Dönemi YYYY-AA biçiminde girin.")
    return result


def mode(state, requested):
    observed = [s["mode"] for s in state["sources"].values()]
    observed += [f["mode"] for f in state.get("service",{}).get("files",[])]
    if state.get("data_mode"):
        observed.append(state["data_mode"])
    if observed and any(m!=requested for m in observed):
        raise ValueError("Kurgusal örnek ve gerçek kayıtlar için ayrı çalışma alanları kullanın.")
    return requested


def workspace_mode(state):
    return state.get("data_mode") or next((s["mode"] for s in state["sources"].values()),None) or next(
        (s["mode"] for s in state.get("service",{}).get("files",[])),None)


def history(item,event,details):
    item.setdefault("history",[]).append({"at":now(),"event":event,"details":details})


def initiator(data,bucket,values,identifier=None):
    identifier=identifier or uuid4().hex
    item={"id":identifier,"at":now(),**values}
    data[bucket][identifier]=item
    history(item,"Oluşturuldu","")
    return item


def operation(state,body):
    data=desk(state)
    identifier=body.get("id")
    if identifier:
        item=get(data,"operations",identifier)
        changes={"status":choice(body,"status",OP_STATES),"owner":text(body,"owner"),
                 "next":text(body,"next"),"due":optional_day(body,"due"),"note":text(body,"note"),
                 "current_owner":text(body,"current_owner")}
        if not changes["note"] and changes["status"]=="Tamamlandı" and item["status"]!="Tamamlandı":
            raise ValueError("Tamamlama kararının gerekçesini nota yazın.")
        item.update(changes)
        history(item,changes["status"]," · ".join(v for v in changes.values() if v))
        return item
    status=choice(body,"status",OP_STATES)
    note=text(body,"note")
    if status=="Tamamlandı" and not note:
        raise ValueError("Tamamlama kararının gerekçesini nota yazın.")
    date_value=day(body.get("date"))
    state["data_mode"]=mode(state,workspace_mode(state) or ("Örnek veri" if body.get("example") else "Gerçek veri"))
    return initiator(data,"operations",{"company":text(body,"company",True),"title":text(body,"title",True),
        "kind":choice(body,"kind",OP_TYPES),"number":text(body,"number",True),"unit":text(body,"unit"),
        "date":date_value,"period":period(body,date_value),"source_status":text(body,"source_status"),
        "current_owner":text(body,"current_owner"),"status":status,"owner":text(body,"owner"),
        "next":text(body,"next"),"due":optional_day(body,"due"),"note":note,"refs":[]})


def import_operations(state,body):
    data=desk(state)
    source=state["sources"].get(body.get("source"))
    if not source:
        raise ValueError("Önce bir Excel/CSV kaynağı içe aktarın.")
    fallback=choice(body,"kind",OP_TYPES)
    company=text(body,"company",True)
    default_unit=text(body,"unit")
    duplicates=0
    skipped=[{"number":r["number"],"reason":r["error"]} for r in source["issues"]]
    groups=defaultdict(list)
    for row in source["rows"]:
        v=row["values"]
        number=v.get("voucher") if fallback=="Fiş" else v.get("document")
        number=number or v.get("document") or v.get("voucher")
        if not number or not v.get("title") or ("company" in source["mapping"] and norm(v.get("company"))!=norm(company)):
            skipped.append({"number":row["number"],"reason":"Numara, unvan veya seçili şirket kapsamı uygun değil."})
            continue
        groups[(v[source["spec"]["date_field"]],norm(v["title"]),norm(v.get("account")),norm(number))].append((row,number))
    added=0
    for (when,title,acct,number), entries in groups.items():
        identifier=key(["operation",norm(company),fallback,when,title,acct,number])
        refs=[{"id":source["id"],"name":source["name"],"sheet":source["sheet"],"row":r["number"]} for r,_ in entries]
        if identifier in data["operations"]:
            item=data["operations"][identifier]
            new_refs=[v for v in refs if v not in item["refs"]]
            if new_refs:
                item["refs"].extend(new_refs)
                history(item,"Ek kaynak bağlandı",source["name"])
            duplicates+=1
            continue
        first,n=entries[0]
        def common(field):
            values={r["values"].get(field,"") for r,_ in entries}
            return next(iter(values)) if len(values)==1 else ""
        state["data_mode"]=mode(state,source["mode"])
        item=initiator(data,"operations",{"company":company,"title":first["values"]["title"],"kind":fallback,"number":n,
            "date":when,"period":when[:7],"unit":common("unit") or default_unit,"source_status":common("status"),
            "current_owner":common("assignee"),"status":OP_STATES[0],"owner":"","next":"","due":"","note":"","refs":refs},identifier)
        conflicts=[label for field,label in [("status","kaynak durumu"),("unit","birim"),("assignee","mevcut sorumlu")]
            if len({r["values"].get(field,"") for r,_ in entries})>1]
        if conflicts:
            item["note"]="Kaynak satırlarında farklı değerler var: "+", ".join(conflicts)
        added+=1
    return {"added":added,"duplicates":duplicates,"skipped":skipped}


def document(state,body):
    data=desk(state)
    if body.get("id"):
        item=get(data,"documents",body["id"])
        linked=text(body,"operation")
        if linked and norm(get(data,"operations",linked)["company"])!=norm(item["company"]):
            raise ValueError("Belge ve işlemin şirketi aynı olmalı.")
        if linked!=item["operation"] and any(m.get("document")==item["id"] for m in data["missing"].values()):
            raise ValueError("Eksik evrak kaydına bağlı belgeyi başka işleme taşıyamazsınız.")
        item.update(operation=linked,status=choice(body,"status",DOC_STATES),review_note=text(body,"note"))
        if item["status"]!="İncelenecek" and not item["review_note"]:
            raise ValueError("İnceleme kararının gerekçesini yazın.")
        history(item,item["status"],item["review_note"])
        return public(item)
    archived=body["file"]
    raw=base64.b64decode(archived["data"],validate=True)
    name=str(archived["name"]).replace("\\","/").split("/")[-1][:200]
    if not name.lower().endswith(".pdf") or not raw.startswith(b"%PDF-") or b"%%EOF" not in raw[-4096:] or len(raw)>10*1024*1024:
        raise ValueError("En fazla 10 MB boyutunda geçerli bir PDF seçin.")
    digest=hashlib.sha256(raw).hexdigest()
    if any(d["digest"]==digest for d in data["documents"].values()):
        raise ValueError("Bu PDF zaten arşivde. Mevcut belgeyi açıp ilişkilendirin.")
    company=text(body,"company",True)
    linked=text(body,"operation")
    if linked and norm(get(data,"operations",linked)["company"])!=norm(company):
        raise ValueError("Belge ve işlemin şirketi aynı olmalı.")
    when=day(body.get("date"))
    state["data_mode"]=mode(state,workspace_mode(state) or ("Örnek veri" if body.get("example") else "Gerçek veri"))
    return public(initiator(data,"documents",{"name":name,"content":archived["data"],"digest":digest,
        "company":company,"kind":choice(body,"kind",DOC_TYPES),"period":period(body,when),"date":when,
        "title":text(body,"title"),"number":text(body,"number"),"note":text(body,"note"),"operation":linked,
        "status":DOC_STATES[0],"review_note":""}))


def missing(state,body):
    data=desk(state)
    if body.get("id"):
        item=get(data,"missing",body["id"])
        if item["status"]=="Kapandı":
            raise ValueError("Bu evrak talebi daha önce kapatıldı.")
        evidence=get(data,"documents",text(body,"document",True))
        op=get(data,"operations",item["operation"])
        if norm(op["company"])!=norm(evidence["company"]) or evidence["kind"]!=item["kind"]:
            raise ValueError("Belge türü ve şirket, evrak talebiyle aynı olmalı.")
        if evidence["operation"] not in ("",item["operation"]):
            raise ValueError("Belge başka bir işleme bağlı.")
        reason=text(body,"note",True)
        evidence["operation"]=item["operation"]
        history(evidence,"Eksik evraka bağlandı",item["id"])
        item.update(document=evidence["id"],status="Kapandı",resolution=reason)
        history(item,"İncelendi ve kapatıldı",reason)
        return item
    op=get(data,"operations",text(body,"operation",True))
    when=day(body.get("date"))
    due=optional_day(body,"due")
    if due and due<when:
        raise ValueError("Hedef tarih talep tarihinden önce olamaz.")
    return initiator(data,"missing",{"operation":op["id"],"date":when,"period":period({},when),"due":due,
        "kind":choice(body,"kind",DOC_TYPES),"contact":text(body,"contact",True),"note":text(body,"note"),
        "status":"Belge bekleniyor","document":"","resolution":""})


def routing_rule(state,body):
    data=desk(state)
    if body.get("id"):
        item=get(data,"rules",body["id"])
        item["active"]=False
        return item
    company,unit,kind=text(body,"company",True),text(body,"unit",True),choice(body,"kind",OP_TYPES)
    identity=[norm(x) for x in (company,unit,kind)]
    if not body.get("confirmed"):
        raise ValueError("Başvuru kuralını doğruladığınızı işaretleyin.")
    if any(x["active"] and x["identity"]==identity for x in data["rules"].values()):
        raise ValueError("Bu kapsam için etkin kural var. Önce önceki kuralı devre dışı bırakın.")
    return initiator(data,"rules",{"company":company,"unit":unit,"kind":kind,"expected":text(body,"expected",True),
        "basis":text(body,"reason",True),"identity":identity,"active":True})


def routing(state,body):
    data=desk(state)
    if body.get("id"):
        item=get(data,"routing",body["id"])
        status=choice(body,"status",ROUTE_STATES)
        reason=text(body,"reason",True)
        item.update(status=status,note=reason)
        history(item,status,reason)
        return item
    rules={tuple(r["identity"]):r for r in data["rules"].values() if r["active"]}
    counts={"created":0,"no_rule":0,"no_owner":0,"matching":0,"existing":0}
    for op in data["operations"].values():
        if op["status"]=="Tamamlandı":
            continue
        rule=rules.get(tuple(norm(op[k]) for k in ("company","unit","kind")))
        if not rule:
            counts["no_rule"]+=1
        elif not op["current_owner"]:
            counts["no_owner"]+=1
        elif norm(op["current_owner"])==norm(rule["expected"]):
            counts["matching"]+=1
        else:
            identifier=key([op["id"],rule["id"],norm(op["current_owner"])])
            if identifier in data["routing"]:
                counts["existing"]+=1
            else:
                initiator(data,"routing",{"operation":op["id"],"rule":rule["id"],"actual":op["current_owner"],
                    "expected":rule["expected"],"basis":rule["basis"],"status":ROUTE_STATES[0],"note":""},identifier)
                counts["created"]+=1
    return counts


def adjustment(state,body):
    data=desk(state)
    identifier=body.get("id")
    if identifier:
        item=get(data,"returns",identifier)
        realized=sum(entry["amount"] for entry in item["receipts"])
        accepted=money(body["accepted"]) if str(body.get("accepted","")).strip() else None
        response=text(body,"response")
        if accepted is not None and (accepted<=0 or accepted<realized or not response) or realized and accepted is None:
            raise ValueError("Kabul tutarı, gerçekleşmelerle uyumlu olmalı. Kabul için karşı tarafın yanıtını kaydedin.")
        item.update(accepted=accepted,response=response,note=text(body,"note"),due=optional_day(body,"due"))
        history(item,"Talep güncellendi",response or item["note"])
        return return_view(item)
    operation_id=text(body,"operation")
    op=get(data,"operations",operation_id) if operation_id else {}
    service_id=text(body,"service")
    accounting=text(body,"accounting")
    related={}
    if service_id:
        from service.domain import findings
        target=next((f for f in findings(state.get("service",{})) if f["id"]==service_id),None) if state.get("service") else None
        if not target:
            raise ValueError("Hizmet gideri bulgusu bulunamadı.")
        if not target["amount"] or target["status"]=="Geçerli ücret":
            raise ValueError("Yalnız tutarı belirlenmiş ve geçerli ücret olarak kapatılmamış bir bulguya talep bağlanabilir.")
        related={"service":service_id,"source_ref":file_ref(target["row"]["source"]),"currency":target["currency"]}
    if accounting:
        run_id,_,result_id=accounting.partition(":")
        run=state["runs"].get(run_id,{})
        target=next((r for r in run.get("results",[]) if r["id"]==result_id),None)
        if not target:
            raise ValueError("Muhasebe kontrol sonucu bulunamadı.")
        if op and norm(op["company"])!=norm(run["spec"]["company"]):
            raise ValueError("Bulgu ve işlemin şirketi aynı olmalı.")
        related.update(accounting=accounting,source_ref="Kontrol "+run_id+" / "+result_id,currency=target["currency"])
    if service_id and accounting:
        raise ValueError("Bir düzeltme talebi için tek bulgu kaynağı seçin.")
    if any((service_id and v.get("service")==service_id) or (accounting and v.get("accounting")==accounting)
           for v in data["returns"].values()):
        raise ValueError("Bu bulgu için bir düzeltme talebi zaten kayıtlı.")
    currency=text(body,"currency").upper() or related.get("currency")
    if not currency or not re.fullmatch("[A-Z]{3}",currency) or related.get("currency",currency)!=currency:
        raise ValueError("Bulgunun üç harfli para birimini kullanın.")
    company=op.get("company") or text(body,"company",True)
    title=op.get("title") or text(body,"title",True)
    when=day(body.get("date"))
    asked=money(body["asked"])
    if asked<=0:
        raise ValueError("Talebe konu tutar pozitif olmalı.")
    taxes={k:money(body[k]) if str(body.get(k,"")).strip() else None for k in ("net","vat","other_tax","gross")}
    state["data_mode"]=mode(state,workspace_mode(state) or ("Örnek veri" if body.get("example") else "Gerçek veri"))
    return return_view(initiator(data,"returns",{"operation":operation_id,"company":company,"title":title,
        "date":when,"period":period({},when),"due":optional_day(body,"due"),"note":text(body,"note"),
        "currency":currency,"asked":asked,"accepted":None,"response":"","receipts":[],**related,**taxes}))


def file_ref(source):
    return f'{source["file"]} / {source["sheet"]} / satır {source["row"]}'


def receipt(state,body):
    data=desk(state)
    item=get(data,"returns",body.get("id"))
    doc=get(data,"documents",text(body,"document",True))
    if norm(doc["company"])!=norm(item["company"]) or (doc["operation"] and item["operation"] and doc["operation"]!=item["operation"]):
        raise ValueError("Gerçekleşme belgesinin şirketi ve ilişkili işlemi talebe uygun olmalı.")
    ref=text(body,"reference",True)
    if any(r["document"]==doc["id"] or (norm(r["reference"])==norm(ref) and norm(v["company"])==norm(item["company"]))
           for v in data["returns"].values() for r in v["receipts"]):
        raise ValueError("Bu belge veya düzeltme referansı daha önce sayıldı. Aynı düzeltmeyi tekrar eklemeyin.")
    amount=money(body["amount"])
    when=day(body.get("date"))
    if not body.get("confirmed") or when<item["date"] or not 0<amount<=(return_view(item)["remaining"] or 0):
        raise ValueError("Belgeyi doğrulayın. Tarih talep tarihinden önce, tutar kabul edilen kalandan fazla olamaz.")
    entry={"id":uuid4().hex,"document":doc["id"],"reference":ref,"kind":choice(body,"kind",RECEIPTS),
           "amount":amount,"date":when,"note":text(body,"note")}
    item["receipts"].append(entry)
    history(item,entry["kind"],ref)
    return return_view(item)


def return_view(item):
    realized=sum(r["amount"] for r in item["receipts"])
    accepted=item["accepted"]
    remaining=None if accepted is None else accepted-realized
    financial={label:sum(r["amount"] for r in item["receipts"] if r["kind"]==label) for label in RECEIPTS}
    return {**item,"realized":realized,"remaining":remaining,"cash":financial["Nakit iade"],
        "offset":financial["Sonraki faturadan düşüm"],"credit_note":financial["İade faturası"],
        "status":"Yanıt bekleniyor" if accepted is None else "Gerçekleşti" if remaining==0 else
                 "Kısmi gerçekleşme" if realized else "Gerçekleşme bekleniyor"}


def public(item):
    return {k:v for k,v in item.items() if k!="content"}


def show(state,body):
    data=desk(state)
    kind=body.get("kind")
    if kind not in ("operations","documents","missing","routing","returns"):
        raise ValueError("Kayıt türü bulunamadı.")
    original=get(data,kind,body.get("id"))
    item=return_view(original) if kind=="returns" else public(original)
    operation_id=item["id"] if kind=="operations" else item.get("operation")
    op=data["operations"].get(operation_id)
    documents=[public(v) for v in data["documents"].values() if (operation_id and v["operation"]==operation_id)
        or v["id"]==item.get("document") or any(r["document"]==v["id"] for r in item.get("receipts",[]))]
    relations={k:[public(v) for v in data[k].values() if operation_id and v.get("operation")==operation_id]
               for k in ("missing","routing","returns")}
    return {"item":item,"operation":op,"documents":documents,"relations":relations}


def presets(state,body):
    data=desk(state)
    name=text(body,"name",True,120)
    if any(norm(p["name"])==norm(name) for p in data["presets"].values()):
        raise ValueError("Bu adla bir rapor ayarı zaten kayıtlı.")
    filters=body["filters"]
    if not isinstance(filters,dict) or filters.get("kind") not in {*KINDS,"accounting","overview"}:
        raise ValueError("Rapor türü seçin.")
    return initiator(data,"presets",{"name":name,"filters":filters})


def backup(state):
    payload=json.dumps(state,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
    return {"format":"muhasebe-calisma-alani","version":1,"digest":hashlib.sha256(payload).hexdigest(),"state":state}


def restore(state,body):
    if not body.get("confirmed"):
        raise ValueError("Mevcut çalışma alanının yerini yedeğin alacağını açıkça onaylayın.")
    archive=body["backup"]
    restored=archive.get("state")
    if archive.get("format")!="muhasebe-calisma-alani" or archive.get("version")!=1 or not isinstance(restored,dict):
        raise ValueError("Geçerli bir çalışma alanı yedeği seçin.")
    required={"sources","runs","templates","follow","aliases","evidence"}
    if not required<=restored.keys() or any(not isinstance(restored[k],list if k=="aliases" else dict) for k in required):
        raise ValueError("Yedeğin kayıt yapısı eksik.")
    if "desk" in restored and (not isinstance(restored["desk"],dict) or any(not isinstance(v,dict) for v in restored["desk"].values())):
        raise ValueError("Yedeğin takip kayıtları okunamadı.")
    if backup(restored)["digest"]!=archive.get("digest"):
        raise ValueError("Yedek bütünlük kontrolü başarısız.")
    counts={k:len(v) for k,v in desk(restored).items()}
    state.clear()
    state.update(restored)
    return counts

