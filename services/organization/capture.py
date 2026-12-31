"""Private capture with optional prospective sharing into one approved library.
A live job requires separate IT and member permissions, plus exact request clearance.
"""
import json
import re
from .store import check, digest, uid, now, Denied
from .membership import identify, matching_library
from .wisdom import allowed_text
from . import wisdom

HEX=re.compile("[0-9a-f]{64}")
DAY=86400


def person(u):
    return digest([u["subject"],u["epoch"],u["workspace"]])


def approved(u,purpose):
    rule=u.get("capture") or {}
    return (u.get("domain")=="org" and rule.get("enabled") is True
            and rule.get("purpose")==purpose and rule.get("model")==u["model"]
            and rule.get("until",0)>now() and bool(rule.get("evidence")))


def sharing_rule(u):
    # An approved model reference alone never confers permission to publish.
    rule=u.get("reference_rule") or {}
    a=rule.get("audience")
    if not (rule.get("allow_auto_share") is True and rule.get("sharing_evidence")
            and rule.get("workspace")==u.get("workspace") and a and rule.get("kb")
            and u.get("targets",{}).get(a)==rule["kb"] and rule["kb"] in u["libraries"]
            and rule.get("model")==u["model"] and rule.get("wk_org")==u["wk_org"]
            and rule.get("until",0)>now()):
        return None
    if ((u["issuer"]=="synthetic" and rule.get("purpose")=="loopback" and rule.get("isolated") is True)
            or (rule.get("issuer")==u["issuer"] and rule.get("purpose")=="sanitized-experience"
                and rule.get("approved_corpus") is True and rule.get("evidence"))):
        return rule


def settings(tx,u):
    rule=u.get("capture") or {}
    sandbox=u.get("issuer")=="synthetic" and u["domain"]=="org"
    live=approved(u,"private-draft")
    enabled=live or (sandbox and rule.get("enabled") is True and not rule.get("purpose"))
    saved=tx.get("capture_setting",person(u),{})
    share=sharing_rule(u) if enabled else None
    if share and not matching_library(tx,u,share["audience"],share["kb"]):
        share=None
    target=share["audience"] if share else ""
    return dict(available=enabled,enabled=enabled and saved.get("enabled",sandbox and rule.get("opt_in") is True),external=live,
                offer=target,share_until=share["until"] if share else 0,
                sharing=bool(share and saved.get("enabled") and saved.get("share_stamp")==digest(share)),
                since=saved.get("since",0),generation=saved.get("generation",0),
                delay=max(1,min(900,int(rule.get("delay",90)))))


def panel_state(tx,u):
    cfg=settings(tx,u)
    if not cfg["enabled"]:
        return cfg
    states=[j["state"] for j in tx.items("capture_job").values()
            if own(u,j) and j["generation"]==cfg["generation"]]
    return dict(cfg,quota_available=budget(tx,u),reconcile=states.count("reconcile"),
                incomplete=sum(states.count(k) for k in ("incomplete","settled_no_output","invalid")),
                processing=sum(states.count(k) for k in ("claimed","sent","settled")))


def own(u,item):
    return item and item["member"]==u["subject"] and item["epoch"]==u["epoch"] and item["workspace"]==u["workspace"]


def available(u,item):
    return own(u,item) and not item.get("done") and ("expires" not in item or item["expires"] > now())


def maintain(tx):
    if tx.get("cursor","capture_sweep",0)+60>now():
        return
    tx.put("cursor","capture_sweep",now())
    for k,d in tx.items("draft").items():
        if d.get("auto") and not d.get("done") and d.get("expires",now()+1)<=now():
            tx.put("draft",k,dict(d,done=True,payload={},reason="expired"))
    for k,j in tx.items("capture_job").items():
        if j["expires"]>now():
            continue
        if j["state"]=="sent":
            status=tx.get("usage",j["receipt"],{}).get("status")
            tx.put("capture_job",k,dict(j,state="settled_no_output" if status in ("accounted","not_submitted") else "reconcile"))
        elif j["state"]=="claimed":
            tx.put("capture_job",k,dict(j,state="cancelled"))
        elif j["state"]=="settled":
            j.pop("candidate",None)
            tx.put("capture_job",k,dict(j,state="expired"))
        elif j["state"]!="reconcile" and j["expires"]+DAY<now():
            tx.drop("capture_job",k)
    for k,v in tx.items("capture_skip").items():
        if v["until"]<=now():
            tx.drop("capture_skip",k)


def who(u):
    return dict(member=u["subject"],epoch=u["epoch"],workspace=u["workspace"])


def check_terms(tx,u,a):
    cfg=settings(tx,u)
    check(cfg["enabled"] and a["generation"]==cfg["generation"],"disabled")
    check(type(a["created"])==int and max(cfg["since"],now()-DAY)<=a["created"]<=now()+10,"expired")
    return cfg


def skip_key(u,evidence):
    return digest([person(u),evidence])


def claim(tx,u,a):
    cfg=check_terms(tx,u,a)
    check(all(HEX.fullmatch(a[k]) for k in ("thread","alias","origin","evidence","prompt")))
    check(1<=a["parts"]<=16)
    key=skip_key(u,a["evidence"])
    if tx.get("capture_skip",key,{}).get("until",0)>now():
        return dict(status="ignored")
    manual=a.get("existing")
    if manual:
        draft=tx.get("draft",manual)
        check(available(u,draft) and draft["action"]=="distill" and not draft.get("auto"))
        if draft.get("alias") and draft["alias"]!=a["alias"]:
            return dict(status="existing")
        tx.put("draft",manual,dict(draft,origin=a["origin"],alias=a["alias"],evidence=a["evidence"],thread=a["thread"]))
        return dict(status="existing")
    old=None
    published=None
    published_at=-1
    for ident,d in tx.items("draft").items():
        if not own(u,d) or d["action"] not in ("distill","suggest"):
            continue
        if d.get("reason") in ("dismissed","expired"):
            continue
        if d.get("origin")==a["origin"] or d.get("evidence")==a["evidence"] or d.get("alias")==a["alias"]:
            return dict(status="existing")
        if d.get("thread")==a["thread"]:
            if available(u,d) and not d.get("kept") and d.get("auto"):
                old=(ident,d["revision"])
            if d.get("kept") and not d.get("done"):
                # A user edit is protected. The new material may only form a separate suggestion.
                a=dict(a,protected_author_copy=True)
            if d.get("published"):
                active=tx.get("version",d["published"],{})
                if active.get("version",0)>published_at:
                    published_at=active.get("version",0)
                    published=d["published"]
    if published:
        from .governance import visible
        if published not in visible(tx,u,False):
            return dict(status="stale")
    existing=tx.items("capture_job")
    for jid,j in existing.items():
        if not own(u,j):
            continue
        same=j["evidence"]==a["evidence"] or j["origin"]==a["origin"]
        if same and j["state"]=="settled" and j["origin"]==a["origin"] and j["evidence"]==a["evidence"]:
            if j["scope"]!=u["scope"] or j["generation"]!=cfg["generation"] or j["expires"]<=now():
                return dict(status="stale")
            return complete(tx,u,jid,j,j["candidate"])
        if same and j["state"]=="claimed" and j["expires"]>now():
            return dict(status="busy")
        if same and (j["state"] not in ("claimed","cancelled") or j["expires"]>now()):
            return dict(status="existing",state=j["state"])
        if j["state"] in ("claimed","sent") and j["expires"]>now():
            return dict(status="busy")
    if not budget(tx,u):
        return dict(status="limit")
    maximum=u["capture"].get("max_tokens",4096)
    check(type(maximum) is int and maximum>0)
    signals=a.get("signals",{})
    check(isinstance(signals,dict) and set(signals)<={"tools","errors","turns","changes","references"}
          and all(type(n) is int and 0<=n<=65536 for n in signals.values()),"invalid")
    job=uid()
    tx.put("capture_job",digest(job),dict(**who(u),signals=signals,max_tokens=maximum,state="claimed",created=a["created"],expires=now()+100,
       generation=cfg["generation"],scope=u["scope"],model=u["model"],previous=old,published=published,protected=a.get("protected_author_copy") is True,
       **{k:a[k] for k in ("thread","alias","origin","evidence","prompt","parts")}))
    return dict(status="claimed",job=job,model=u["model"],max_tokens=maximum)


def lookup(tx,u,token,state):
    job=tx.get("capture_job",digest(token))
    check(own(u,job) and job["state"]==state and job["scope"]==u["scope"] and job["model"]==u["model"]
          and job["expires"]>now(),"stale")
    check_terms(tx,u,job)
    return job


def budget(tx,u):
    day=now()//DAY
    daily=[r for r in tx.items("usage").values() if r["call_kind"]=="distillation" and r["at"]//DAY==day]
    limits=u["capture"]
    return (len(daily)<limits.get("org_daily",0) and
            sum(r["subject"]==u["subject"] for r in daily)<limits.get("daily",0))


def authorize(tx,u,token,body,raw,simulation):
    """Do not treat the model's purpose label as authority. Consume the job once."""
    check((simulation and u["issuer"]=="synthetic" and u["domain"]=="org")
          or (not simulation and approved(u,"private-draft")),"disabled")
    job=lookup(tx,u,token,"claimed")
    check(body.get("stream") is True and 0<body["max_tokens"]<=job.get("max_tokens",700) and not body.get("tools")
          and not body.get("system") and not body.get("tool_choice") and len(body["messages"])==1,"capture_envelope")
    m=body["messages"][0]
    check(m["role"]=="user")
    value=m["content"]
    if isinstance(value,list):
        check(len(value)==1 and value[0]["type"]=="text")
        value=value[0]["text"]
    check(digest(value.encode())==job["prompt"] and len(value.encode())<=24576,"capture_input")
    check(value.startswith("XZ_CAPTURE_V1\n"),"capture_input")
    parts=json.loads(value.split("\n")[-1])
    check(isinstance(parts,list) and len(parts)==job["parts"] and digest(parts)==job["evidence"])
    for part in parts:
        allowed_text(part,6000)
    check(tx.get("capture_skip",skip_key(u,job["evidence"]),{}).get("until",0)<=now())
    check(budget(tx,u),"capture_limit")
    check(not any(r["status"] in ("reserved","reconcile") for r in tx.items("usage").values()
          if r["call_kind"]=="distillation" and r["subject"]==u["subject"]),"reconcile")
    return dict(job,state="sent",wire=digest(raw))


def evidence_parts(body):
    content=body["messages"][0]["content"]
    text=content if isinstance(content,str) else content[0]["text"]
    return json.loads(text.split("\n")[-1])


def model_payload(value,n,parts=None):
    check(set(value)=={"decision","payload","support"} and value["decision"] in ("propose","suggest_revision"))
    data=value["payload"]
    check(isinstance(data,dict) and set(data)<={"title","evidence_level",*wisdom.FIELDS} and
          data.get("evidence_level")=="reported" and data.get("observed_result","").strip())
    data={k:v for k,v in data.items() if v!=""}
    for field in data.values():
        allowed_text(field,1700)
    wisdom.practice(data)
    support=value["support"]
    check(isinstance(support,dict) and set(support)=={"method","limit","observed_result"})
    for field in data.values():
        check(not re.search(r"公司规定|根据制度|制度要求|必须执行|自动发布|^#{1,6} |\n### ",field),"unsupported")
    allowed={"u"+str(i+1) for i in range(n)}
    for k in ("method","limit","observed_result"):
        check(isinstance(support[k],list) and support[k] and set(support[k])<=allowed,"unsupported")
    if parts is not None:
        wisdom.grounded_claims(data,{k:[parts[int(ref[1:])-1] for ref in support[k]]
                                     for k in ("method","observed_result")})
        def numbers(text):
            return set(re.findall(r"\d+(?:\.\d+)?%?|[零一二三四五六七八九十百千万两]+(?=[人天次分秒小时周个月份元])",text))
        for k,text in data.items():
            material=[parts[int(ref[1:])-1] for ref in support[k]] if k in support else parts
            check(numbers(text)<=numbers("\n".join(material)),"unsupported")
    return data


PRIVATE_TURN=re.compile(r"(?:请勿|勿|别|禁止|不(?:要|可|能|用|得)?)(?:再|对外|自动|向外)?(?:发|上传|公开|共享|分享|转发|外传|传播|入库)|本项目|这个项目|以后请|我希望你以后|个人习惯|仅供|不要记录|只给我|仅(?:自己|本人|我)|私下|私密|仅限|个人偏好|项目约定|转述|听说|同事说|假设|假如|不要整理|别记|仅本次|不留稿|不记录|内部专用|隐私|禁止传播|身份证|手机|电话|住址|病假|简历|工资|人名|[\d]{7,}|@|https?://|[\\\/]|(?:do not|don't) share|private",re.I)


def parse_output(output,n,parts=None):
    try:
        text=output.decode("utf8") if isinstance(output,bytes) else output
        fence=re.fullmatch(r"\s*```(?:json)?\s*(\{.*\})\s*```\s*",text,re.S|re.I)
        v=json.loads(fence[1] if fence else text)
        if v["decision"] in ("skip","hold"):
            return dict(decision=v["decision"])
        if v["decision"] in ("project","preference"):
            note=allowed_text(v["text"],500)
            check(parts and any(note in p for p in parts) and not re.search("仅本次|仅这次|临时|这一次",note))
            return dict(decision=v["decision"],payload=dict(kind=v["decision"],text=note))
        if v["decision"]=="lesson":
            # A correction without an observed outcome is only a private proposal.
            data=v["payload"]
            check(parts and set(data)=={"title","scenario","method","limit"} and
                  any(data["method"] in p for p in parts))
            for item in data.values():
                allowed_text(item)
            data=dict(data,evidence_level="proposal")
            wisdom.practice(data)
            return dict(decision="lesson",payload=data)
        payload=model_payload(v,n,parts)
        # Do not persist raw turns or pass a client assertion of publishability.
        safe=bool(parts and v["decision"]=="propose" and not any(PRIVATE_TURN.search(p) for p in parts)
                  and not any(PRIVATE_TURN.search(p) for p in payload.values())
                  and all(len(p)<180 for p in payload.values())
                  and all(any(term.strip() in p for p in parts)
                          for term in re.split("[;；、，|]",payload.get("aliases","")) if term.strip())
                  and not ({"interpretation","suggestion"} & payload.keys()))
        return dict(decision=v["decision"],payload=payload,support=v["support"],shareable=safe)
    except (ValueError,KeyError,TypeError,AttributeError,Denied,RecursionError):
        return dict(decision="invalid")


def settled(tx,key,receipt,output,parts=None):
    # Save only validated, bounded fields during settlement. A later authenticated
    # finish, or matching cursor after a restart, must validate the owner again.
    job=tx.get("capture_job",key)
    if not job or job["state"]!="sent" or job["receipt"]!=receipt:
        return
    r=tx.get("usage",receipt)
    if r["status"]!="accounted" or r.get("reason")!="end_turn" or r.get("result_digest")!=digest(output):
        tx.put("capture_job",key,dict(job,state="incomplete" if r["status"]=="accounted" else "reconcile"))
        return
    candidate=parse_output(output,job["parts"],parts)
    tx.put("capture_job",key,dict(job,state="settled",candidate=candidate,expires=min(job["created"]+DAY,now()+3600)))


def finish(tx,u,a):
    key=digest(a["job"])
    job=tx.get("capture_job",key)
    check(own(u,job))
    if job["state"] in ("drafted","skip","hold","superseded","existing","invalid"):
        return dict(status=job["state"])
    if job["state"] in ("sent","reconcile","incomplete","settled_no_output"):
        return dict(status=job["state"])
    job=lookup(tx,u,a["job"],"settled")
    receipt=tx.get("usage",job["receipt"])
    check(receipt and receipt["status"]=="accounted" and receipt["reason"]=="end_turn"
          and receipt.get("result_digest")==digest(a["output"].encode()),"unverified")
    return complete(tx,u,key,job,job["candidate"])


def complete(tx,u,key,job,value):
    job.pop("candidate",None)
    def done(state):
        tx.put("capture_job",key,dict(job,state=state))
        return dict(status=state)
    if tx.get("capture_skip",skip_key(u,job["evidence"]),{}).get("until",0)>now():
        return done("superseded")
    if value["decision"] in ("skip","hold","invalid"):
        return done(value["decision"])
    payload=value["payload"]
    if value["decision"] in ("preference","project"):
        if any(available(u,d) and d["action"]=="suggest" and d["payload"].get("kind")==payload["kind"]
               and d["payload"].get("text")==payload["text"] for d in tx.items("draft").values()):
            return done("existing")
        ident=uid()
        tx.put("draft",ident,dict(**who(u),action="suggest",auto=True,payload=payload,
            revision=uid(),at=now(),expires=now()+30*DAY,origin=job["origin"],alias=job["alias"],evidence=job["evidence"]))
        job["draft"]=ident
        return done("drafted")
    previous=job.get("published")
    deps=[]
    if previous:
        from .governance import visible
        base=visible(tx,u,False).get(previous)
        if not base or base["author"]!=u["subject"]:
            return done("superseded")
        payload["title"]=base["title"]
        deps=[e["key"] for e in base["links"] if e["type"]=="BASED_ON"]
    for d in tx.items("draft").values():
        if own(u,d) and d["action"]=="distill" and not d.get("reason") and (
            d.get("origin")==job["origin"] or d.get("evidence")==job["evidence"] or
            (not d.get("auto") and d.get("alias")==job["alias"])):
            return done("existing")
    ident=uid()
    if job["previous"]:
        ident,revision=job["previous"]
        prior=tx.get("draft",ident)
        if not available(u,prior) or prior["revision"]!=revision or prior.get("kept"):
            return done("superseded")
    if value["decision"]=="lesson" and (previous or job["previous"] and prior["payload"].get("observed_result")):
        return done("hold")
    tx.put("draft",ident,dict(**who(u),action="distill",auto=True,payload=payload,revision=uid(),
        support=value.get("support"),signals=job.get("signals",{}),dependencies=deps,basis_version=previous,at=now(),expires=now()+30*DAY,thread=job["thread"],origin=job["origin"],
        alias=job["alias"],evidence=job["evidence"],suggested_revision=bool(previous) or job.get("protected",False) or value["decision"]=="suggest_revision"))
    job["draft"]=ident
    if (value.get("shareable") and not previous and not job["previous"] and not job.get("protected")
            and job.get("signals",{}).get("references")==0):
        publish_if_consented(tx,u,job,ident,payload)
    return done("drafted")


def publish_if_consented(tx,u,job,ident,payload):
    from .governance import enroll_version
    cfg=settings(tx,u)
    if not (cfg["sharing"] and cfg["generation"]==job["generation"] and job["created"]>cfg["since"]):
        return
    proof=sharing_rule(u)
    title,text,conditions=wisdom.practice(payload)
    published=enroll_version(tx,u,"experience",title,dict(text=text),cfg["offer"],conditions=conditions)
    key=published["id"]
    row=tx.get("version",key)
    check(row.get("reference_clean"),"redact")
    consent=dict(generation=cfg["generation"],stamp=digest(proof),workspace=u["workspace"])
    tx.put("version",key,dict(row,auto_consent=consent))
    tx.put("draft",ident,dict(tx.get("draft",ident),done=True,payload={},published=key))
    job["published"]=key


def still_consented(tx,row,author):
    consent=row.get("auto_consent")
    if not consent:
        return True
    u=dict(author,subject=row["author"],workspace=consent["workspace"],domain="org")
    cfg=settings(tx,u)
    return (cfg["sharing"] and cfg["generation"]==consent["generation"]
            and cfg["offer"]==row["audience"] and consent["stamp"]==digest(sharing_rule(u)))


def scoped_libraries(tx,u):
    from .governance import space,visible
    saved=tx.get("workspace_scope",space(u),{})
    # Only the libraries already used by this workspace and a proposed publication
    # target can influence a private turn. Legacy stamps may lack the library list.
    libs=set(saved["libraries"]) if "libraries" in saved else {r["kb"] for r in visible(tx,u).values()}
    if (target:=sharing_rule(u)) and settings(tx,u)["sharing"]:
        libs.add(target["kb"])
    return libs


def credentials(org,token,role):
    with org.db.read() as tx:
        member=identify(tx,token,role)
        check(member["domain"]=="org")
        libraries=scoped_libraries(tx,member)
    org.wk.verify(member)
    for kb in libraries:
        org.wk.readable(member["subject"],kb)
    return libraries


def current(tx,token,role,libraries):
    from .governance import authorized
    u=authorized(tx,token,role)
    check(scoped_libraries(tx,u)<=libraries,"stale")
    return u


def dispatch(org,token,op,a):
    check(isinstance(a,dict))
    libraries=credentials(org,token,"capture")
    with (org.db.read() if op=="status" else org.db.tx()) as tx:
        u=current(tx,token,"capture",libraries)
        if op=="status":
            return settings(tx,u)
        if op=="claim":
            return claim(tx,u,a)
        if op=="cancel":
            key=digest(a["job"])
            job=tx.get("capture_job",key)
            check(own(u,job) and job["scope"]==u["scope"])
            if job["state"] in ("claimed","sent","settled"):
                job.pop("candidate",None)
                tx.put("capture_job",key,dict(job,state="cancelled" if job["state"]=="claimed" else "discarded",expires=now()))
            return dict(status="cancelled")
        check(op=="finish")
        return finish(tx,u,a)


def change(tx,u,a):
    cfg=settings(tx,u)
    check(cfg["available"] and type(a["enabled"])==bool and a["generation"]==cfg["generation"],"conflict")
    for k,j in tx.items("capture_job").items():
        if own(u,j) and j["state"] in ("claimed","settled","sent"):
            j.pop("candidate",None)
            tx.put("capture_job",k,dict(j,state="cancelled" if j["state"]=="claimed" else "discarded"))
    if tx.get("capture_setting",person(u),{}).get("share_stamp"):
        # A cursor can expire while the native index is still processing. Read
        # staging IDs, not all versions or the file bodies of other publishers.
        from .governance import retire_version
        for r in tx.many("version",tx.keys("staging")).values():
            c=r.get("auto_consent")
            if (c and r["author"]==u["subject"] and r["author_epoch"]==u["epoch"] and
                    c["workspace"]==u["workspace"] and c["generation"]==cfg["generation"] and
                    r["state"] in ("queued","uploading","indexing","reconcile","review")):
                retire_version(tx,r)
    target=a.get("share_to","")
    check(isinstance(target,str) and (not target or (a["enabled"] and cfg["offer"]==target)),"scope")
    tx.put("capture_setting",person(u),dict(enabled=a["enabled"],since=now(),generation=cfg["generation"]+1,
           share_stamp=digest(sharing_rule(u)) if target else ""))
    return settings(tx,u)


def manage(tx,u,d,key,action,a):
    check(available(u,d) and d["action"]=="distill" and d["revision"]==a["revision"],"conflict")
    if action=="dismiss":
        if d.get("evidence"):
            tx.put("capture_skip",skip_key(u,d["evidence"]),dict(until=now()+30*DAY))
        tx.put("draft",key,dict(d,done=True,payload={},reason="dismissed"))
        return dict(status="dismissed")
    check(action=="keep")
    payload={**d["payload"],**a.get("edits",{})}
    if d.get("auto"):
        check(set(payload)<={"title","evidence_level",*wisdom.FIELDS} and payload.get("evidence_level")!="artifact")
        for val in payload.values():
            if val:allowed_text(val)
    wisdom.practice(payload)
    kept=dict(d,payload=payload,kept=True,revision=uid())
    kept.pop("expires",None)
    tx.put("draft",key,kept)
    return dict(status="kept")


def preapprove(tx,row,binding):
    """Only an independently cleared library can grant access to a new clean version."""
    from .governance import permit
    rule=binding.get("reference_rule",{})
    audience=row["audience"]
    local=binding["issuer"]=="synthetic" and rule.get("purpose")=="loopback" and rule.get("isolated") is True
    reviewed=(rule.get("purpose")=="sanitized-experience" and rule.get("evidence")
              and rule.get("issuer")==binding["issuer"] and rule.get("approved_corpus") is True)
    if not ((local or reviewed) and row["kind"]=="experience" and rule.get("kb")==row["kb"]
            and rule.get("audience")==audience and rule.get("wk_org")==binding["wk_org"]
            and rule.get("model")==binding["model"] and rule.get("until",0)>now()):
        return
    if not matching_library(tx,binding,audience,row["kb"]) or not row.get("reference_clean"):
        return
    permit(tx,row["id"],"model",rule.get("evidence") or "local synthetic library",rule["until"],rule["model"])


class DraftReceipt:
    """Bounded evidence for a single authorized job. Never parse partial outputs."""
    def __init__(self,key,parts):
        import hashlib
        self.key,self.parts=key,parts
        self.hash=hashlib.sha256()
        self.output=bytearray()

    def feed(self,piece):
        self.hash.update(piece)
        if len(self.output)+len(piece)<=16384:
            self.output.extend(piece)

    def hexdigest(self):
        return self.hash.hexdigest()

    def settle(self,tx,rid):
        settled(tx,self.key,rid,bytes(self.output),self.parts)


def request_job(path,label,body):
    if label and label.startswith("xz-distill."):
        token=label.split(".",1)[1]
        check(path=="/anthropic/v1/messages" and len(token)==30)
        return token
    if not body.get("tools") and not body.get("system") and len(body.get("messages",[]))==1:
        value=body["messages"][0].get("content","")
        if isinstance(value,list) and len(value)==1:
            value=value[0].get("text","")
        check(not isinstance(value,str) or not value.startswith("XZ_CAPTURE_V1\n"),"missing_grant")


def begin_request(org,token,work,body,raw,simulation,reserve):
    libraries=credentials(org,token,"model")
    with org.db.tx() as tx:
        member=current(tx,token,"model",libraries)
        job=authorize(tx,member,work,body,raw,simulation)
        rid=reserve(tx,member,"distillation")
        key=digest(work)
        tx.put("capture_job",key,dict(job,receipt=rid,wire=tx.get("usage",rid)["wire"]))
        return rid,DraftReceipt(key,evidence_parts(body))
