"""Member collaboration plugin. Only confirmed panel writes, never model-callable.
A recipient snapshot intersects live authority. No payload in receipts or notifications.
"""
import base64
import binascii
import datetime as dt
import re
from .store import check, digest, now, uid
from .governance import authorized, scope
from .membership import audience_ok

INTENTS = ("分享", "复核", "补充", "接续", "讨论", "决策", "通知", "汇报", "分工汇总")
READS = ("desk", "open", "download", "report", "changes")
SUFFIXES = {"xlsx","xls","doc","docx","pdf","pptx","ppt","png","jpg","jpeg","webp","txt","csv","md","tsv"}


def string(value, size, optional=False):
    check(isinstance(value,str) and len(value)<=size and (optional or value.strip())
          and not any(c in value for c in ("\x00","\u202e","\u202d")), "invalid")
    return value.strip()


def identifiers(a):
    check(isinstance(a,list) and all(isinstance(i,str) and 0<len(i)<=128 for i in a),"invalid")
    return sorted(set(a))


def files(tx, items):
    check(isinstance(items,list),"invalid")
    out=[]
    seen=set()
    for entry in items:
        check(isinstance(entry,dict),"invalid")
        name=string(entry.get("name"),180)
        check(not re.search(r'[\x00-\x1f<>:"/\\|?*]',name)
              and name.rsplit(".",1)[-1].lower() in SUFFIXES and "." in name
              and not re.match(r"(?i)^(?:com\d|lpt\d|aux|prn|nul|con)\s*\.",name),"filename")
        check(name.casefold() not in seen,"duplicate_file")
        seen.add(name.casefold())
        data=entry.get("data")
        check(isinstance(data,str) and len(data)<=11_500_000,"invalid")
        try:
            raw=base64.b64decode(data,validate=True)
        except (binascii.Error,ValueError):
            check(False,"invalid")
        key=uid()
        tx.put("team_blob",key,data)
        out.append(dict(id=key,name=name,size=len(raw),sha256=digest(raw)))
    return out


def directory(tx,u):
    # Same managed organization and active employee domain. Never send WK IDs or secrets.
    return {s:b for s,b in tx.items("binding").items() if s!="@worker" and b["enabled"]
            and "org" in b.get("domains",[]) and b.get("issuer")==u["issuer"] and b.get("wk_org")==u.get("wk_org")}


def team_ok(team,people,s):
    if not team or s not in people or s not in team["members"]:
        return False
    b=people[s]
    return (team["members"][s]["epoch"]==b["epoch"] and audience_ok(b,team["scope"])
            and (not team["until"] or team["until"]>now()))


def permitted(row,people,teams,s):
    if not row or row.get("withdrawn") or s not in people:
        return False
    if row["recipients"].get(s)!=people[s]["epoch"] or not audience_ok(people[s],row["scope"]):
        return False
    if row["team"]:
        g=teams.get(row["team"])
        if not team_ok(g,people,s) or g["members"][s]["stamp"]!=row["stamps"].get(s):
            return False
    return True


def access(row,people,teams,s):
    return bool(row and permitted(row,people,teams,s) and permitted(row,people,teams,row["owner"]))


def own(tx,s):
    return tx.get("team_index",s,{})


def notify(tx,recipients,key,actor):
    seq=tx.bump("collab")
    for person in recipients:
        index=own(tx,person)
        index[key]=dict(seq=seq,unread=person!=actor)
        tx.put("team_index",person,index)
    return seq


def inbox_entry(row,s,people,teams,marker):
    item=brief(row,s)
    if item["mine"]:
        recipients=[p for p in row["recipients"] if p!=s and access(row,people,teams,p)]
        item.update(recipients=recipients,readCount=sum(p in row["receipts"] for p in recipients),
                    confirmedCount=sum(row["states"].get(p)=="确认" for p in recipients),
                    doneCount=sum(row["states"].get(p)=="完成" for p in recipients))
    return dict(item,**marker)


def brief(row,s):
    fields=("id","title","owner","team","scope","intent","revision","version","root","at","updated","due","ack","period","topic")
    out={k:row[k] for k in fields}
    out["files"]=row["files"]
    out["mine"]=row["owner"]==s
    out["progress"]=row["states"].get(s,"")
    return out


def identity_tag(person, binding):
    # Compare only the people the user actually selected, not changes elsewhere in the directory.
    return digest([person, binding["issuer"], binding["epoch"]])


def verify_selection(a,s,people,selected):
    check(a.get("selection")=={p:identity_tag(p,people[p]) for p in selected if p!=s},"roster")


def verify_sources(tx,u,a):
    """Recheck shared input in the transaction that creates the private copy."""
    if "report_check" in a:
        info=a["report_check"]
        check(isinstance(info,dict) and isinstance(info.get("query"),dict) and
              info["query"].get("include_deliveries") is True and "shared_inputs" in a,"source_changed")
    if "shared_inputs" not in a:
        return
    keys=identifiers(a["shared_inputs"])
    check(keys and u["domain"]=="org" and not tx.get("restore","hold") and u.get("scope") and scope(tx,u)==u["scope"],"source_changed")
    people=directory(tx,u)
    teams=tx.items("team")
    if "report_check" in a:
        latest=report(tx,u["subject"],people,teams,info["query"])
        check(latest["snapshot"]==info.get("snapshot"),"source_changed")
    rows=tx.many("team_item",keys)
    check(all(access(rows.get(k),people,teams,u["subject"]) for k in keys),"source_changed")


def mutate_group(tx,s,people,teams,a):
    key=string(a["id"],128) if a.get("id") else uid()
    old=teams.get(key)
    if a.get("id"):
        check(old and old["owner"]==s and team_ok(old,people,s))
        check(a.get("revision")==old["revision"],"stale")
    boundary=old["scope"] if old else string(a["scope"],128)
    title=string(a.get("title"),80)
    members=identifiers(a["members"]+[s]) if isinstance(a.get("members"),list) else []
    check(s in members and all(k in people and audience_ok(people[k],boundary) for k in members),"scope")
    verify_selection(a,s,people,members)
    until=a.get("until",0)
    check(type(until)==int and (until==0 or now()<until<253402300800),"invalid")
    # A re-invitation cannot resurrect past grants.
    stamps={k:old["members"][k] if team_ok(old,people,k) else dict(stamp=uid(),epoch=people[k]["epoch"])
            for k in members}
    tx.put("team",key,dict(id=key,title=title,owner=s,scope=boundary,members=stamps,until=until,
                          revision=old["revision"]+1 if old else 1))
    return dict(id=key)


def fresh(tx,s,people,teams,a):
    boundary=string(a["scope"],128)
    key=uid()
    group=string(a.get("team",""),128,True)
    stamps={}
    if group:
        g=teams.get(group)
        check(team_ok(g,people,s) and boundary==g["scope"])
        check(g["revision"]==a.get("groupRevision"),"stale")
        targets=sorted(p for p in g["members"] if team_ok(g,people,p))
        stamps={p:g["members"][p]["stamp"] for p in targets}
    else:
        check(isinstance(a.get("to"),list),"invalid")
        targets=identifiers(a.get("to",[])+[s])
        if a.get("everyone"):
            check(set(targets)=={p for p,b in people.items() if audience_ok(b,boundary)},"stale")
    check(len(targets)>1 and all(p in people and audience_ok(people[p],boundary) for p in targets),"scope")
    check(isinstance(a.get("to"),list) and identifiers(a["to"]+[s])==targets,"stale")
    verify_selection(a,s,people,targets)
    title=string(a["title"],120)
    intent=a["intent"]
    check(intent in INTENTS,"invalid")
    row=dict(id=key,root=key,owner=s,at=now(),scope=boundary,team=group,revision=0,version=1,latest=key,
             title=title,intent=intent,due=date(a["due"]) if a.get("due") else "",ack=a.get("ack") is True,
             period="",topic="",states={},receipts={},stamps=stamps,recipients={p:people[p]["epoch"] for p in targets})
    if intent=="汇报":
        note=tx.get("work_note",a["note"])
        check(note and note["owner"]==s and not note.get("submitted") and note["revision"]==a["noteRevision"],"stale")
        row.update(period=note["period"],topic=note["topic"],body=note["body"],title=note["title"],
                   coordination=note["coordination"],date=note["date"])
        tx.put("work_note",note["id"],dict(note,submitted=key))
    return row


def deliverable(tx,row,s):
    return digest([row["id"],s])


def submit_result(tx,s,row,a,withdraw):
    # Private returns never enter the group discussion or a shared receipt.
    check(row["intent"]=="分工汇总" and row["latest"]==row["id"] and s!=row["owner"],"stale")
    key=deliverable(tx,row,s)
    prior=tx.get("team_result",key,{})
    check(type(a.get("revision")) is int and a["revision"]==prior.get("revision",0),"stale")
    item=dict(author=s,revision=a["revision"]+1,at=now(),withdrawn=withdraw)
    if withdraw:
        check(prior and not prior["withdrawn"],"stale")
    else:
        value=string(a.get("value",""),23,True)
        check(not value or re.fullmatch(r"-?[0-9]{1,15}(?:\.[0-9]{1,6})?",value),"invalid")
        item.update(value=value,summary=string(a["summary"],4000),
                    source=string(a["source"],200),as_of=date(a["as_of"]))
        check(item["as_of"]==row["as_of"],"stale")
    tx.put("team_result",key,item)
    notify(tx,[row["owner"],s],row["id"],s)
    return dict(id=row["id"],revision=item["revision"])


def private_returns(tx,row,s,members):
    if row["intent"]!="分工汇总":
        return {}
    current=row["id"]==row["latest"]
    keys=[deliverable(tx,row,k) for k in members if k!=row["owner"] and (s==row["owner"] or s==k)]
    returns=tx.many("team_result",keys) if current else {}
    return dict(metric=row["metric"],as_of=row["as_of"],
                returns=[returns[k] for k in keys if k in returns])


def publish(tx,u,row,a,people,teams,drive_enabled):
    from . import drive
    s=u["subject"]
    refs=a.get("drive_refs",[])
    check(not refs or drive_enabled,"disabled")
    drive.link_delivery(tx,u,row,refs)
    if row["intent"]=="分工汇总":
        check(not a.get("files"),"invalid")
        row.update(metric=string(a["metric"],80),as_of=date(a["as_of"]))
        string(a.get("body"),5000)
    if row["intent"]!="汇报":
        row["body"]=string(a.get("body",""),500000,True)
    row["files"]=files(tx,a.get("files",[]))
    check(row["body"] or row["files"] or refs,"empty")
    row["updated"]=now()
    row["revision"]+=1
    key=row["id"]
    history=tx.get("team_series",row["root"],[])
    for item in history:
        tx.put("team_item",item,dict(tx.get("team_item",item),latest=key))
    tx.put("team_series",row["root"],history+[key])
    tx.put("team_item",key,row)
    notify(tx,[p for p in row["recipients"] if access(row,people,teams,p)],key,s)
    return dict(id=key,revision=row["revision"],
                delivered_versions=[tx.get("drive_grant",gid)["version"] for gid in row["drive_links"]])


def date(value):
    check(isinstance(value,str) and re.fullmatch(r"\d{4}-\d\d-\d\d",value),"invalid")
    try:
        return dt.date.fromisoformat(value).isoformat()
    except ValueError:
        check(False,"invalid")


def note_write(tx,s,a):
    key=string(a["id"],128) if a.get("id") else uid()
    previous=tx.get("work_note",key)
    if a.get("id"):
        check(previous and previous["owner"]==s and not previous.get("submitted"))
        check(previous["revision"]==a.get("revision"),"stale")
    period=a["period"]
    check(period in ("记录","周报","月报","项目复盘"),"invalid")
    note=dict(id=key,title=string(a["title"],120),body=string(a["body"],100000),owner=s,period=period,
              date=date(a["date"]),at=now(),topic=string(a["topic"],120),
              coordination=string(a.get("coordination",""),3000,True),revision=(previous or {}).get("revision",0)+1)
    tx.put("work_note",key,note)
    keys=tx.get("work_index",s,{})
    keys[key]=note["at"]
    tx.put("work_index",s,keys)
    return dict(id=key,revision=note["revision"])


def visible_items(tx,s,people,teams):
    index=own(tx,s)
    rows=tx.many("team_item",index)
    return [rows[k] for k in sorted(index,key=lambda x:-index[x]["seq"]) if access(rows.get(k),people,teams,s)]


def sent_items(tx,s,people,teams,start,end,topic):
    # A send is my action. Recipient actions are a current, per-version status, not my output.
    series={}
    zone=dt.timezone(dt.timedelta(hours=8))
    for item in visible_items(tx,s,people,teams):
        if item["owner"]!=s or item["intent"]=="汇报":
            continue
        day=dt.datetime.fromtimestamp(item["at"],zone).date().isoformat()
        if not start<=day<=end or topic and item["title"]!=topic:
            continue
        old=series.get(item["root"])
        if old and old["version"]>=item["version"]:
            continue
        summary=inbox_entry(item,s,people,teams,{})
        if not summary["recipients"]:
            continue
        series[item["root"]]=dict(id=item["id"],root=item["root"],title=item["title"],day=day,
            intent=item["intent"],version=item["version"],superseded=item["latest"]!=item["id"],
            confirmed=summary["confirmedCount"],done=summary["doneCount"],total=len(summary["recipients"]))
    return sorted(series.values(),key=lambda r:(r["day"],r["id"]))


def report(tx,s,people,teams,a):
    start,end=date(a["start"]),date(a["end"])
    check(start<=end,"invalid")
    grouped={}
    group=a.get("team")
    if group:
        check(team_ok(teams.get(group),people,s))
        source=[r for r in visible_items(tx,s,people,teams) if r["team"]==group and r["intent"]=="汇报"]
    else:
        source=list(tx.many("work_note",tx.get("work_index",s,{})).values())
    for row in sorted(source,key=lambda r:(r["date"],r["at"],r["id"])):
        if not start<=row["date"]<=end or (a.get("topic") and a["topic"]!=row["topic"]):
            continue
        if a.get("source") and row["period"]!=a["source"]:
            continue
        entry=grouped.setdefault(row["topic"],dict(facts={},help=[]))
        fact=" ".join(row["body"].split())
        summary=entry["facts"].setdefault(fact,dict(text=row["body"],authors=[],sources=[]))
        if row["owner"] not in summary["authors"]:
            summary["authors"].append(row["owner"])
        summary["sources"].append([row["date"],row["id"]])
        if row["coordination"] and row["coordination"] not in entry["help"]:
            entry["help"].append(row["coordination"])
    result=dict(topics={k:dict(facts=list(v["facts"].values()),help=v["help"]) for k,v in grouped.items()})
    if a.get("include_deliveries") is True:
        check(not group and a.get("source") in (None,"","记录"),"invalid")
        result["sent"]=sent_items(tx,s,people,teams,start,end,a.get("topic"))
        result["snapshot"]=digest(result)
    return result


def handler(tx,u,op,a,drive_enabled=False):
    s=u["subject"]
    if op=="note":
        verify_sources(tx,u,a)
        return note_write(tx,s,a)
    people=directory(tx,u)
    check(s in people)
    teams=tx.items("team")
    if op in ("changes","desk"):
        # Expirations also invalidate active views when nobody writes to the database.
        groups=[dict(g,members=[k for k in g["members"] if team_ok(g,people,k)]) for g in teams.values() if team_ok(g,people,s)]
        cursor=digest([s,own(tx,s),groups,tx.get("team_revision",s,0),
                       sorted((k,b["epoch"],sorted(x for x in u["audiences"] if audience_ok(b,x) and audience_ok(u,x)))
                          for k,b in people.items())])
        if op=="changes":
            return dict(cursor=cursor)
    if op=="group":
        return mutate_group(tx,s,people,teams,a)
    if op=="report":
        return report(tx,s,people,teams,a)
    if op=="desk":
        visible=[r for r in visible_items(tx,s,people,teams) if r["id"]==r["latest"]]
        mine=own(tx,s)
        scopes=[k for k in u["audiences"] if audience_ok(u,k)]
        accounts=tx.many("account",people)
        roster={p:dict(tag=identity_tag(p,b),name=accounts.get(p,{}).get("name") or p,scopes=[k for k in scopes if audience_ok(b,k)])
                for p,b in people.items() if any(audience_ok(b,k) for k in scopes)}
        notes=tx.many("work_note",tx.get("work_index",s,{})).values()
        inbox=[inbox_entry(r,s,people,teams,mine[r["id"]]) for r in visible]
        # Only show the member their own submission state, never a peer's receipt.
        tasks={deliverable(tx,v,s):v for v in inbox if not v["mine"] and v["intent"]=="分工汇总"}
        for k,result in tx.many("team_result",tasks).items():
            if result["author"]==s and not result["withdrawn"]:
                tasks[k]["returned"]=True
        if drive_enabled:
            from .drive import delivery_files
            links=delivery_files(tx,u,visible,people,teams)
            for item in inbox:
                if item["id"] in links:
                    item["linked"]=[{k:f[k] for k in ("name","number","newer") if k in f} for f in links[item["id"]]]
        return dict(me=s,people=roster,groups=groups,scopes=scopes,cursor=cursor,
                    inbox=inbox,
                    notes=[{k:v for k,v in r.items() if k not in ("body","coordination")} for r in sorted(notes,key=lambda x:-x["at"])])
    if op=="private":
        note=tx.get("work_note",a["id"])
        check(note and note["owner"]==s)
        return note
    if op=="send":
        return publish(tx,u,fresh(tx,s,people,teams,a),a,people,teams,drive_enabled)
    key=string(a["id"],100)
    row=tx.get("team_item",key)
    check(access(row,people,teams,s))
    if op=="open":
        thread=tx.many("team_post",row.get("posts",[]))
        members=[p for p in row["recipients"] if access(row,people,teams,p)]
        history=tx.get("team_series",row["root"],[key])
        # All versions inherit the initial recipient/grant snapshot. Opening one still checks access.
        from . import drive
        linked=drive.linked_files(tx,u,row,people,teams) if drive_enabled else []
        return dict(brief(row,s),body=row["body"],references=linked,members=members,history=history,
                    states={p:v for p,v in row["states"].items() if p in members},
                    receipts={p:v for p,v in row["receipts"].items() if p in members},latest=row["latest"],
                    coordination=row.get("coordination",""),**private_returns(tx,row,s,members),posts=[thread[k] for k in row.get("posts",[])])
    if op in ("submit","retract"):
        return submit_result(tx,s,row,a,op=="retract")
    if op=="download":
        for part in row["files"]:
            if part["id"]==a["file"]:
                return dict(**part,data=tx.get("team_blob",part["id"]))
        check(False)
    if op=="read":
        index=own(tx,s)
        check(index[key]["seq"]==a["seq"],"stale")
        index[key]["unread"]=False
        tx.put("team_index",s,index)
        row["receipts"][s]=now()
        tx.put("team_revision",row["owner"],tx.bump("collab"))
        tx.put("team_item",key,row)
        return dict(id=key)
    if op=="withdraw":
        check(row["owner"]==s)
        # A withdrawal is for the entire lineage, including the first attachment.
        for item in tx.get("team_series",row["root"],[key]):
            old=tx.get("team_item",item)
            from . import drive
            drive.unlink_delivery(tx,old)
            tx.put("team_item",item,dict(old,withdrawn=True))
        for member in row["recipients"]:
            tx.put("team_revision",member,tx.bump("collab"))
        return dict(id=key)
    check(op in ("post","update","respond") and row["latest"]==key,"stale")
    check(any(p!=s and access(row,people,teams,p) for p in row["recipients"]),"no_recipient")
    if op=="update":
        check(row["owner"]==s and row["intent"]!="汇报")
        check(row["revision"]==a["revision"],"stale")
        newkey=uid()
        updated=dict(row,id=newkey,revision=0,version=row["version"]+1,latest=newkey,states={},receipts={},posts=[],at=now())
        return publish(tx,u,updated,a,people,teams,drive_enabled)
    if op=="respond":
        state=a.get("state")
        check(s!=row["owner"] and state in ("确认","接手","退回","完成"),"invalid")
        old=row["states"].get(s)
        check((state in ("确认","接手","退回") and old in (None,"确认","退回")) or
              (state in ("退回","完成") and old=="接手"),"conflict")
        row["states"][s]=state
        message=state+" "+string(a.get("text",""),5000,True)
    else:
        message=string(a["text"],100000)
    post=dict(id=uid(),author=s,text=message,at=now(),kind=op)
    tx.put("team_post",post["id"],post)
    row.setdefault("posts",[]).append(post["id"])
    row.update(updated=now(),revision=row["revision"]+1)
    tx.put("team_item",key,row)
    notify(tx,[p for p in row["recipients"] if access(row,people,teams,p)],key,s)
    return dict(id=key,revision=row["revision"])


def dispatch(org,token,op,a):
    if op=="drive":
        from .drive import dispatch as drive
        return drive(org,token,a)
    readonly=op in READS+("private",)
    with (org.db.read() if readonly else org.db.tx()) as tx:
        u=authorized(tx,token,"panel")
        check(u["domain"]=="org" and not tx.get("restore","hold"),"stale")
        fresh_context=bool(u["scope"] and scope(tx,u)==u["scope"])
        check(fresh_context or op in ("desk","changes","private","note"),"stale")
        enabled=bool(getattr(org,"drive",None))
        if readonly:
            result=handler(tx,u,op,a,enabled)
            if getattr(org,"drive",None) and op in ("desk","changes"):
                result["drive"]=True
                result["delivery_protocol"]="version-links-v1"
                result["cursor"]=digest([result["cursor"],tx.get("epoch","drive/"+u["subject"],0)])
            if op in ("desk","changes"):
                result["context_stale"]=not fresh_context
                result["cursor"]=digest([result["cursor"],fresh_context])
            return result
        parts=["collab",op]
        _,previous=org.confirmation(tx,u,parts,a)
        if previous:
            return previous["result"]
        return org.confirmed(tx,u,parts,a,handler(tx,u,op,a,enabled))
