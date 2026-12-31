"""Organization-specific provenance and feedback. No model, chat transcript or retrieval engine."""
import re
from .store import check, uid, digest, now, Denied

FIELDS = {"scenario":"场景","method":"做法","limit":"限制","applies_to":"适用对象",
          "exceptions":"例外","observed_result":"观察结果","aliases":"业务别称与常见问法","relations":"业务关系",
          "interpretation":"当事人判断（主观）","suggestion":"改进建议（未验证）"}
LEVELS = {"proposal":"待验证建议","reported":"本人报告","artifact":"有产物可核"}
REASONS = {"scope":"场景不符","missing":"条件遗漏","stale":"可能过时","policy":"制度冲突","other":"其他"}
CREDENTIAL = re.compile(r"(?<!\d)(?:1[3-9]\d{9}|\d{17}[\dXx])(?!\d)|[\w.+-]+@[\w.-]+\.\w+|(?:工资|薪酬|绩效|姓名|员工编号|工号)\s*[:：]\s*\S|(?:sk-|Bearer )[a-zA-Z0-9_-]{12,}")


def clean(text, limit=4000):
    check(isinstance(text,str) and len(text)<=limit)
    check(not CREDENTIAL.search(text), "redact")
    return text.strip()


PRIVATE=re.compile(r"工号|员工编号|姓名|仅限个人|保密|薪酬|薪资|病历|医疗记录|投诉|身份证|联系方式|诊断|不要记录|请勿记录|不留痕|https?://|[A-Za-z]:[\\/]|[<>]|[\x00-\x08]",re.I)


def allowed_text(text, maximum=1700):
    check(isinstance(text,str) and text.strip() and len(text)<=maximum and not PRIVATE.search(text),"redact")
    return clean(text,maximum)


def grounded_claims(payload, evidence):
    """Ground only the factual columns. Never store a raw conversation as evidence."""
    def norm(s):
        check(isinstance(s,str),"unsupported")
        return re.sub(r"\s+", "", s).strip("，。；！？、,.;!?“”")
    for k in ("method","observed_result"):
        field=norm(payload.get(k,""))
        # Do not cut out the negation immediately before the quoted action/result.
        check(field and any(re.search(r"(?<!未)(?<!不)(?<!没)(?<!没有)(?<!并非)(?<!建议)(?<!准备)(?<!计划)"+re.escape(field),norm(p))
                            for p in evidence[k]),"unsupported")
        check(not re.search(r"^(?:建议|不妨|可以试|打算|计划|准备|预计|假如|如果|希望|考虑|下次|请|帮我)|(?:请|帮我|麻烦).{0,12}(?:压缩|写成|改写|总结|整理成)|(?:压成|写成|改成).{0,4}(?:句话|句交接|段话|字以内)",field),"unsupported")


def practice(payload):
    values={k:clean(payload.get(k,"")) for k in FIELDS}
    check(all(values[k] for k in ("scenario","method","limit")))
    check(max(len(values[k]) for k in ("aliases","relations"))<180)
    level=payload.get("evidence_level","proposal")
    check(level in LEVELS and (level=="proposal" or values["observed_result"]))
    title=clean(payload["title"],180)
    check(title)
    text="证据性质 · "+LEVELS[level]+"\n\n"+"\n\n".join(
        "### "+label+"\n"+values[k] for k,label in FIELDS.items() if values[k])
    check(len(text)<=20000)
    return title, text, dict(evidence_level=level, **{k:v[:180] for k,v in values.items()
                                                     if v})


def anchor(row):
    return {k:row[k] for k in ("id","title","kind","audience","digest","state","version","conditions")}


def complete_practice(row):
    """Truncated fields cannot prove coverage. Check exact text reconstruction."""
    if row.get("kind")!="experience" or not row.get("original"):
        return False
    try:
        _,text,_=practice(dict(row["conditions"],title=row["title"]))
        return digest(text.encode())==row["original"]
    except (Denied,KeyError,ValueError,TypeError,AttributeError):
        return False


def receipt(tx,u,r,cid,channel):
    token="XZ-"+uid()[:18]
    record=dict(member=u["subject"],workspace=u["workspace"],epoch=u["epoch"],version=r["id"],
                channel=channel,chunk=cid,revision=r["chunks"][cid],at=now(),approval=r.get("approval"))
    tx.put("source_read",token,record)
    tx.put("opened",digest([u["subject"],u["workspace"],r["id"],channel]),token)
    return token


def verify_read(tx,u,key,live,channel):
    check(isinstance(key,str))
    read=tx.get("source_read",key)
    check(read and read["channel"]==channel and read["member"]==u["subject"]
          and read["epoch"]==u["epoch"] and read["workspace"]==u["workspace"],"stale")
    r=live.get(read["version"])
    check(r and r["chunks"].get(read["chunk"])==read["revision"] and
          (channel=="panel" or r.get("approval")==read["approval"]),"stale")
    return r,read


def observe(tx,u,a,live):
    # Only the DSH host can submit. Keep opaque message/turn aliases, never model output.
    alias=a["alias"]
    check(re.fullmatch("[0-9a-f]{64}",alias) and re.fullmatch("[0-9a-f]{64}",a["turn"]))
    refs=a["citations"]
    reads=a.get("reads",refs)
    check(isinstance(refs,list) and isinstance(reads,list) and reads and
          all(isinstance(t,str) for t in reads+refs) and set(refs)<=set(reads))
    refs=list(dict.fromkeys(refs))
    reads=list(dict.fromkeys(reads))
    calls=a.get("calls",{})
    check(isinstance(calls,dict) and all(k in reads and re.fullmatch("[0-9a-f]{64}",v) for k,v in calls.items()))
    key=digest([u["subject"],u["workspace"],u["epoch"],alias])
    action=digest([a["turn"],reads,refs,calls])
    old=tx.get("delivery",key)
    if old:
        check(old.get("action",digest([old["turn"],old["refs"],old["refs"],{}]))==action,"conflict")
    else:
        accepted=[]
        for token in reads:
            raw=tx.get("source_read",token)
            check(raw and raw["channel"]=="tool" and raw["member"]==u["subject"] and
                  raw["epoch"]==u["epoch"] and raw["workspace"]==u["workspace"],"stale")
            if raw["at"]+3600<=now():
                continue
            try:
                verify_read(tx,u,token,live,"tool")
                accepted.append(token)
            except Denied:
                continue
        check(accepted,"stale")
        tx.put("delivery",key,dict(member=u["subject"],workspace=u["workspace"],epoch=u["epoch"],
               refs=[t for t in refs if t in accepted],reads=accepted,action=action,
               calls={k:calls[k] for k in accepted if k in calls},turn=a["turn"],at=now()))
    return dict(status="linked")


def delivery(tx,u,alias):
    key=digest([u["subject"],u["workspace"],u["epoch"],alias])
    row=tx.get("delivery",key)
    check(row,"empty")
    return key,row


def latest(tx,s,key,context):
    return tx.get("feedback",digest([s,key,context]),{})


def feedback_state(v):
    return {k:v[k] for k in ("seq","value","reason","outcome","note","use") if k in v}


def signal(tx,r,reason,context="",evidence=None):
    key=digest([r["id"],reason,context])
    old=tx.get("improvement",key)
    if not old:
        tx.put("improvement",key,dict(version=r["id"],owner=r["author"],reason=reason,
               state="pending",at=now(),context=context,evidence=evidence or []))
    return key


def update_signals(tx,r,values=None):
    votes=[v for v in (values if values is not None else tx.items("feedback").values()) if v["version"]==r["id"] and v.get("author_summary") and
           v.get("channel")=="delivery" and v["value"]=="unsuitable" and v["at"]>=now()-30*86400]
    for reason in REASONS:
        people={v["member"] for v in votes if v.get("reason")==reason}
        key=digest([r["id"],reason,"reports"])
        old=tx.get("improvement",key)
        if len(people)>=2 or (reason=="policy" and people):
            if old and old["state"]=="no_signal":
                tx.put("improvement",key,dict(old,state="pending",at=now()))
            else:
                signal(tx,r,reason,"reports")
        elif old and old["state"]=="pending":
            tx.put("improvement",key,dict(old,state="no_signal"))


def warning(tx,key,notices=None):
    # No author identity, vote counts, private notes or claims about the actual rule.
    ident=digest([key,"policy","reports"])
    alert=notices.get(ident,{}) if notices is not None else tx.get("improvement",ident,{})
    return "有人报告制度可能冲突，请先核对现行原文" if alert.get("state")=="pending" else ""


def vote(tx,u,r,a,internal,live):
    s=u["subject"]
    check(r["author"]!=s)
    token=a["receipt"]
    alias=a.get("delivery")
    if alias:
        context,d=delivery(tx,u,alias)
        check(token in d.get("reads",d["refs"]))
        source,_=verify_read(tx,u,token,live,"tool")
    else:
        context="reading"
        source,_=verify_read(tx,u,token,internal,"panel")
    check(source["id"]==r["id"])
    previous=latest(tx,s,r["id"],context)
    check(a.get("expected",0)==previous.get("seq",0),"conflict")
    value=a["value"]
    check(value in ("helpful","unsuitable","retracted"))
    reason=a.get("reason","")
    use=a.get("use","") if value!="retracted" else ""
    check(not use or (alias and use in ("method","avoid","compare")))
    outcome=a.get("outcome","")
    check(not outcome or use not in ("avoid","compare"),"conflict")
    check(not (outcome=="effective" and value=="unsuitable"),"conflict")
    check(not reason or value=="unsuitable" and reason in REASONS)
    check(not outcome or alias and value!="retracted" and outcome in ("adopted","effective","problem"))
    check(value!="retracted" or previous.get("value") in ("helpful","unsuitable"))
    note=clean(a.get("note",""),600) if value!="retracted" else ""
    if a.get("draft"):
        item=tx.get("draft",a["draft"])
        check(item and not item.get("done") and item["member"]==s and item["workspace"]==u["workspace"]
              and item["epoch"]==u["epoch"] and item["action"]=="feedback" and item["payload"]["target"]==r["id"])
        tx.put("draft",a["draft"],dict(item,done=True,payload={}))
    seq=tx.bump("feedback")
    v=dict(member=s,version=r["id"],context=context,author_summary=bool(alias and a.get("author_summary") is True
           and a.get("share_result") is True),epoch=u["epoch"],channel="delivery" if alias else "reading",
           value=value,reason=reason,outcome=outcome,use=use,seq=seq,at=now())
    tx.put("feedback_event",str(seq),v)
    tx.put("feedback",digest([s,r["id"],context]),dict(v,note=note))
    if alias:
        from .practice import record
        record(tx,u,r,"rating",context,a)
    update_signals(tx,r)
    return dict(status="recorded",feedback=feedback_state(dict(v,note=note)))


def summaries(tx,owned):
    # One batch per panel, without re-reading all deliveries for each version.
    counts={k:dict(viewed=0,cited=0,rated=0,helpful=0,avoided=0,adopted=0,reported=0,effective=0) for k in owned}
    if not counts:
        return counts
    reads=tx.items("source_read")
    for d in tx.items("delivery").values():
        for version in {reads.get(ref,{}).get("version") for ref in d["refs"]}:
            if version in counts:
                counts[version]["cited"]+=1
    outcomes=tx.items("outcomes")
    feedback=tx.items("feedback")
    rows=tx.many("version",counts)
    who=tx.many("binding",{v["member"] for group in (feedback,outcomes) for v in group.values() if v["version"] in counts})
    def shared(v):
        from .membership import audience_ok
        member=who.get(v["member"])
        row=rows.get(v["version"])
        return (row and v.get("author_summary") and member and member["enabled"] and member["epoch"]==v.get("epoch")
                and row["kb"] in member["libraries"] and audience_ok(member,row["audience"]))
    for v in tx.items("exposure").values():
        if v["version"] in counts:
            counts[v["version"]]["viewed"]+=1
    for v in outcomes.values():
        if v["version"] in counts and shared(v):
            c=counts[v["version"]]
            c["adopted"]+=int(v["value"] in ("adopted","adapted","effective","problem"))
            c["reported"]+=int(v["value"] in ("effective","problem"))
            c["effective"]+=int(v["value"]=="effective")
            c["avoided"]+=int(v["value"]=="avoid")
    for key,vote in feedback.items():
        if not shared(vote) or vote.get("channel")!="delivery" or vote["value"]=="retracted" or vote["version"] not in counts:
            continue
        c=counts[vote["version"]]
        c["rated"]+=1
        c["helpful"]+=int(vote["value"]=="helpful")
        if key in outcomes:
            continue
        c["avoided"]+=int(vote.get("use")=="avoid")
        c["adopted"]+=int(bool(vote["outcome"]))
        c["reported"]+=int(vote["outcome"] in ("effective","problem"))
        c["effective"]+=int(vote["outcome"]=="effective")
    return counts


def panels(tx,u,records,live):
    by_id={r["id"]:r for r in records}
    result=[]
    for k,item in tx.items("improvement").items():
        if (item["owner"]!=u["subject"] or item["version"] not in by_id or
            item["state"]!="pending" or not all(x in live for x in item["evidence"])):
            continue
        r=by_id[item["version"]]
        label={"result":"多次反馈遇到问题，建议核对适用条件","basis":"依据已变，请核对适用条件","comparison":"有新的实践对照建议",
               **REASONS}.get(item["reason"],"检查适用条件")
        result.append(dict(id=k,title=r["title"],version=r["version"],key=r["id"],label=label,
                           detail=item.get("detail","")))
    return result


def soft_links(tx,r,live,pairs=None):
    items=[]
    for pair in pairs if pairs is not None else tx.items("relation").values():
        keys=pair["keys"]
        if r["id"] not in keys or any(k not in live or pair["digests"][k]!=live[k]["digest"] for k in keys):
            continue
        other=live[next(k for k in keys if k!=r["id"])]
        items.append(dict(title=other["title"],kind=other["kind"],resource=other["resource"],
                          version=other["version"],conditions=other.get("conditions",{}),
                          relation=pair["kind"],method=pair["method"]))
    return items


def connect(tx,r,other,method):
    if r["id"]==other["id"] or r["audience"]!=other["audience"] or r["kb"]!=other["kb"]:
        return
    keys=sorted([r["id"],other["id"]])
    tx.put("relation",digest(keys),dict(keys=keys,kind="candidate",method=method,at=now(),
           sections={row["id"]:[[cid,row["chunks"][cid][0]] for cid in row["order"]] for row in (r,other)},
           digests={v["id"]:v["digest"] for v in (r,other)}))
