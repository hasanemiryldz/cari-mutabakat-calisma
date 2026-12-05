import base64

from .domain import empty, findings, ingest
from .importer import FIELDS, REQUIRED, validate
from file_reader import day, fingerprint, read_file
from storage import key

__all__ = ["FIELDS", "REQUIRED", "process", "view", "link_evidence", "scope", "review"]


def process(state, body, action):
    from workspace import mode
    data=state.setdefault("service",empty())
    kind=body["kind"]
    if kind not in ("charges","closures","services"):
        raise ValueError("Ücret, kapanış veya hizmet listesi seçin.")
    raw=base64.b64decode(body["data"],validate=True)
    if len(raw)>10*1024*1024:
        raise ValueError("En fazla 10 MB yükleyin.")
    name=str(body["name"]).replace("\\","/").split("/")[-1]
    sheets,sheet,header,source=read_file(name,raw,body.get("sheet"))
    digest=fingerprint(raw)
    duplicate=any(f["hash"]==digest and f["sheet"]==sheet and f["kind"]==kind for f in data["files"])
    if action=="preview":
        return {"pages":sheets,"sheet":sheet,"header":header,"duplicate":duplicate,
                "rows":[{"number":n,"cells":cells} for n,cells,_ in source[:8]]}
    rows,errors,skipped=validate(kind,header,source,body["mapping"])
    if action=="validate":
        return {"valid":len(rows),"errors":errors,"skipped":skipped}
    mode(state,"Örnek veri" if body.get("example") else "Gerçek veri")
    result=ingest(data,{**body,"name":name,"sheet":sheet},rows,errors,skipped,digest)
    data.setdefault("originals",{})[digest]={"name":name,"content":body["data"]}
    return result


def view(state):
    data=state.get("service") or empty()
    cases={r.get("service"):r["id"] for r in state.get("desk",{}).get("returns",{}).values() if r.get("service")}
    links=data.get("evidence",{})
    return {"files":data["files"],"scope":data["service_scope"],"findings":[{**f,"case":cases.get(f["id"]),
            "evidence":links.get(closure_key(f))} for f in findings(data)]}


def closure_key(finding):
    if not finding["closure"]:
        return ""
    location=finding["closure"]["source"]
    return key([location["hash"],location["sheet"],location["row"]])


def review(state, body):
    from workspace import history, text
    finding = next((f for f in view(state)["findings"] if f["id"] == body.get("id")), None)
    if not finding:
        raise ValueError("İncelenecek hizmet bulgusu bulunamadı.")
    status = body.get("status")
    if status not in ("İncelemede", "Ek bilgi bekleniyor", "Geçerli ücret"):
        raise ValueError("Bir inceleme kararı seçin.")
    if status == "Geçerli ücret" and finding["case"]:
        raise ValueError("Bu bulgunun bağlı talebi var. Sonucu iade kaydından takip edin.")
    reason = text(body, "reason", True)
    record = state["service"]["findings"].setdefault(finding["id"], {})
    record.update(status=status, review_reason=reason)
    history(record, status, reason)
    return record


def link_evidence(state,body):
    from workspace import desk,get,history
    data=state.get("service")
    finding=next((f for f in findings(data) if f["id"]==body.get("id")),None) if data else None
    if not finding or not closure_key(finding):
        raise ValueError("Önce kapanış kaydını içe aktarın.")
    if not body.get("confirmed"):
        raise ValueError("Belgenin bu kapanışa ait olduğunu doğrulayın.")
    document=get(desk(state),"documents",body.get("document"))
    result={"id":document["id"],"name":document["name"]}
    data.setdefault("evidence",{})[closure_key(finding)]=result
    history(document,"Hizmet kapanışına bağlandı",finding["sub"])
    return result


def scope(state,body):
    data=state.get("service")
    if not data or not data["services"]:
        raise ValueError("Önce eksiksiz hizmet listesini yükleyin.")
    if not body.get("confirmed"):
        data["service_scope"]=None
        return None
    start,end=day(body.get("start")),day(body.get("end"))
    if start>end:
        raise ValueError("Kapsam başlangıcı bitişten sonra olamaz.")
    data["service_scope"]={"start":start,"end":end}
    return data["service_scope"]

