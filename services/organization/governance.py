"""Transactional authority. Only scoped interfaces in api.py are exposed to members."""
import difflib
from . import catalog
from .wisdom import signal, allowed_text
from .store import check, now, uid, digest, Denied
from .membership import identify, audience_ok, matching_library


def event(tx, row, active):
    seq = tx.bump("outbox")
    key = row["id"]
    changes = dict(key=key, digest=row["digest"], sequence=seq, event=uid(), active=active,
                   links=row["links"], version=row["version"], resource=row["resource"],
                   approval=row.get("approval"), at=now())
    if row["kind"]=="experience" and row.get("conditions",{}).get("method"):
        from .insight import method,transfer
        from .ontology import topic
        changes["topic"]=topic(tx.org,row)
        changes["method"]=digest([tx.org,method(row)])
        channel=transfer(row)
        if channel:
            changes.update(technique=digest([tx.org,"technique",channel[0]]),
                           scene=digest([tx.org,"scene",channel[1]]))
    if row.get("assertions"):
        from .ontology import endpoints
        changes["objects"]=sorted(endpoints(row))
    tx.put("outbox", str(seq).zfill(16), changes)
    from .temporal import schedule
    if active:
        tx.put("published",key,dict(at=changes["at"],event=changes["event"]))
    schedule(tx,key)


def retire_version(tx,r):
    if r["state"]=="active":
        invalidate(tx,r["id"],"withdrawn")
    else:
        tx.put("version",r["id"],dict(r,state="withdrawn"))
    # Never retain a second copy in logical backups once processing is cancelled.
    tx.drop("staging",r["id"])
    state="pending" if r.get("doc") else (
        "reconcile" if r["state"] in ("uploading","reconcile") else "cancelled")
    tx.put("cleanup",r["id"],dict(state=state,at=now()))
    return dict(status="withdrawn",cleanup=state)


def invalidate(tx, key, state):
    pending = [(key, state)]
    while pending:
        key, reason = pending.pop()
        old = tx.get("version", key)
        if not old or old["state"] != "active":
            continue
        old["state"] = reason
        for item_id,item in tx.items("improvement").items():
            if item["version"]==key and item["state"]=="pending":
                tx.put("improvement",item_id,dict(item,state="superseded" if reason=="replaced" else "closed"))
        if reason=="review":
            signal(tx,old,"basis")
        tx.put("version", key, old)
        event(tx, old, False)
        tx.bump("sources")
        for row in tx.items("version").values():
            if row["state"] == "active" and any(edge["key"] == key and edge["type"] != "REPLACES"
                                                for edge in row["links"]):
                pending.append((row["id"], "review"))


def permit(tx, key, purpose, evidence, expiry, model):
    """Called by trusted operations only. Independent of a member's consent to share."""
    row = tx.get("version", key)
    check(row and row["state"] == "active" and purpose == "model" and evidence and expiry > now())
    item = dict(id=uid(), key=key, digest=row["digest"], purpose=purpose, evidence=evidence,
                expiry=expiry, model=model, domain=row["audience"])
    tx.put("approval", item["id"], item)
    if row.get("approval"):
        tx.bump("sources")
    row["approval"] = item["id"]
    tx.put("version", key, row)
    from .temporal import schedule
    schedule(tx,key)
    return item["id"]


def visible(tx, member, for_model=True, keys=None):
    # A narrow recheck must include every hard dependency, even if not in the result.
    if keys is None and hasattr(tx,"cached"):
        rows,approvals=catalog.load(tx)
    elif (hasattr(tx,"cached") and isinstance(keys,(dict,set,list,tuple)) and len(keys)>=400):
        # Beyond one Unit.many batch, reuse the generation-checked raw snapshot.
        # Keep the same dependency closure and recompute every permission below.
        versions,approvals=catalog.load(tx)
        rows={}
        pending=set(keys)
        while pending:
            fresh={k:versions[k] for k in pending if k in versions}
            rows.update(fresh)
            pending={e["key"] for r in fresh.values() for e in r.get("links",[])
                     if e["type"]!="REPLACES"}-rows.keys()
    else:
        rows = tx.items("version") if keys is None else tx.many("version", keys)
        edge_rows=list(rows.values()) if keys is not None else []
        while edge_rows:
            deps={e["key"] for r in edge_rows for e in r.get("links",[]) if e["type"]!="REPLACES"}-rows.keys()
            fresh=tx.many("version",deps)
            rows.update(fresh)
            edge_rows=list(fresh.values())
        approvals=tx.many("approval",[r["approval"] for r in rows.values() if r.get("approval")
            and r["state"]=="active" and r["kb"] in member["libraries"] and audience_ok(member,r["audience"])]) if for_model else {}

    result = {}
    at=now()
    audiences=set(member["audiences"])-set(member.get("deny",[]))
    audiences={k for k in audiences if member.get("audience_until",{}).get(k,at+1)>at}
    libraries=set(member["libraries"])
    if keys is None and for_model and hasattr(tx,"model_groups"):
        # Members are checked at each lookup. Mixed windows use per-version time checks.
        for (kb,audience,model),(group,start,end) in tx.model_groups.items():
            if kb not in libraries or audience not in audiences or model!=member["model"]:
                continue
            if start<=at<end:
                result.update(group)
            else:
                for key,row in group.items():
                    if row["effective"]<=at<approvals[row["approval"]]["expiry"]:
                        result[key]=row
        return dependencies(result,tx.linked_versions)
    for key, row in rows.items():
        if row["state"] != "active" or row["audience"] not in audiences:
            continue
        if row["kb"] not in libraries or row["effective"] > at:
            continue
        if for_model:
            approval = approvals.get(row.get("approval"))
            if not (approval and approval["expiry"] > at and approval["digest"] == row["digest"]
                    and approval["key"] == key and approval["purpose"] == "model"
                    and approval["model"] == member["model"] and approval["domain"] == row["audience"]):
                continue
        result[key] = row
    return dependencies(result,tuple(k for k,r in result.items() if r.get("links")))


def dependencies(result,linked):
    # A derived version may never widen the scope or approval of its basis.
    while True:
        blocked=[k for k in linked if k in result and any(e["type"]!="REPLACES" and e["key"] not in result
                                                        for e in result[k]["links"])]
        if not blocked:
            return result
        for k in blocked:
            del result[k]


def enroll_version(tx, user, kind, title, payload, audience, previous=None, dependencies=(), effective=0, conditions=None):
    check(kind in ("experience", "policy", "document") and title.strip() and len(title) <= 180)
    check(audience_ok(user,audience) and audience in user["targets"])
    kb = user["targets"][audience]
    check(kb in user["libraries"])
    if kind=="experience":
        check(matching_library(tx,user,audience,kb),"scope")
    key, s, links = uid(), user["subject"], []
    old = tx.get("version", previous) if previous else None
    if previous:
        check(old and (old["state"]=="active" or (kind=="experience" and old["state"]=="review" and old.get("doc"))) and old["audience"] == audience and old["kind"] == kind and old["kb"]==kb)
        check(old["author"] == s or (kind != "experience" and user.get("publisher")))
        links.append(dict(type="REPLACES", key=previous))
    if kind != "experience":
        check(user.get("publisher") and payload.get("bytes"))
    check(isinstance(dependencies,(list,tuple)))
    for dep in dict.fromkeys(dependencies):
        source=visible(tx,user,False).get(dep)
        check(source and source["audience"]==audience and source["kb"]==kb and dep!=previous)
        links.append(dict(type="BASED_ON", key=dep))
    if old and kind == "policy":
        check(old["title"].strip()==title.strip(), "conflict")
    row = dict(id=key, resource=old["resource"] if old else uid(), version=old["version"]+1 if old else 1,
               previous=previous, links=links, author=s, author_epoch=user["epoch"], audience=audience,
               kind=kind, kb=kb, anchor_schema=2, state="queued", title=title, effective=effective or now(),
               conditions=conditions or {}, digest=digest([kind, title, payload, audience, previous, links, effective,conditions]),
               original=digest(bytes.fromhex(payload["bytes"]) if "bytes" in payload else payload["text"].encode()))
    if kind=="experience" and user.get("reference_rule"):
        try:
            allowed_text(title)
            allowed_text(payload["text"],20000)
            row["reference_clean"]=True
        except Denied:
            row["reference_clean"]=False
    tx.put("version", key, row)
    tx.put("staging", key, payload)
    return dict(id=key, digest=row["digest"], state=row["state"], model_visible=False)


def activate(tx, row):
    check(row["state"] == "ready" and row["effective"] <= now(), "pending_review")
    old = row["previous"]
    if old:
        prev=tx.get("version",old)
        check(prev["state"]=="active" or (prev["state"]=="review" and row["kind"]=="experience"),"stale")
    for link in row["links"]:
        if link["type"]=="REPLACES":
            continue
        check(tx.get("version", link["key"])["state"] == "active", "stale")
    if row["kind"] == "policy":
        for other in tx.items("version").values():
            if other["kind"] == "policy" and other["state"] == "active" and other["id"] != old:
                check((other["title"].strip(), other["audience"]) != (row["title"].strip(), row["audience"]), "conflict")
    if old:
        if prev["state"]=="review":
            tx.put("version",old,dict(prev,state="replaced"))
            for key,item in tx.items("improvement").items():
                if item["version"]==old and item["state"]=="pending":
                    tx.put("improvement",key,dict(item,state="superseded"))
        else:
            invalidate(tx,old,"replaced")
        for link in row["links"]:
            if link["type"] != "REPLACES":
                check(tx.get("version", link["key"])["state"] == "active", "stale")
    row["state"] = "active"
    tx.put("version", row["id"], row)
    tx.drop("staging", row["id"])
    tx.bump("release")
    event(tx, row, True)
    # Scenario membership is inferred on authorized read; persisting every pair is quadratic.


def issue(tx, subject, domain, workspace, ttl=900):
    binding = tx.get("binding", subject)
    check(binding and binding["enabled"] and domain in ("personal", "org", "processing") and 0 < ttl <= 3600)
    check(domain in binding["domains"] and workspace in binding["workspaces"])
    tokens = {}
    launch=uid()
    stamp = None
    if domain == "org":
        stamp = scope(tx, dict(binding, subject=subject, workspace=workspace),opening=True)
    for audience in (["model", "mcp", "panel", "observer", "capture"] if domain == "org" else ["model"]):
        token = uid()
        tx.put("ticket", digest(token), dict(subject=subject, audience=audience, domain=domain,
               workspace=workspace, epoch=binding["epoch"], expires=now()+ttl,
               scope=stamp,launch=launch,credentials=tx.get("epoch","credentials/"+subject,0)))
        tokens[audience] = token
    return tokens


def space(u):
    return digest([u["subject"],u["epoch"],u["workspace"]])


def scope(tx,u,*,opening=False):
    """The scope stamp follows data actually returned to DSH. Old broad stamps remain conservative."""
    key=space(u)
    saved=tx.get("workspace_scope",key)
    if saved:
        wanted={k[7:]:v for k,v in saved["grants"].items() if k.startswith("source/")}
        rows=visible(tx,u,True,wanted)
        memory=tx.get("memory",u["subject"],{})
        notes={k[5:]:v for k,v in saved["grants"].items() if k.startswith("note/")}
        annotations=tx.many("annotations",notes)
        supports={k[9:]:v for k,v in saved["grants"].items() if k.startswith("practice/")}
        if supports:
            from .practice import collect
            _,available=collect(tx,u,{k:rows[k] for k in supports if k in rows})
            if any(k not in available or available[k][0]!=p or not set(ids)<=set(available[k][1])
                   for k,(p,ids) in supports.items()):
                if not opening:
                    return None
                stamp=uid()
                tx.put("workspace_scope",key,dict(stamp=stamp,grants={},libraries=[]))
                return stamp
        temporal={k[5:]:v for k,v in saved["grants"].items() if k.startswith("time/")}
        permitted=tx.many("time_grant",temporal)
        if ((not temporal or not tx.get("cursor","time_paused",False)) and
            all(permitted.get(k,{}).get("id")==v and permitted[k]["expiry"]>now() for k,v in temporal.items()) and
            all(k in annotations and digest(annotations[k])==v and annotations[k].get("until",0)>now()
                for k,v in notes.items()) and
            all(rows.get(k,{}).get("approval")==v for k,v in wanted.items()) and
            all(memory.get(k[7:],{}).get("digest")==v and memory[k[7:]].get("approved_until",0)>now()
                for k,v in saved["grants"].items() if k.startswith("memory/"))):
            return saved["stamp"]
    if opening:
        stamp=uid()
        tx.put("workspace_scope",key,dict(stamp=stamp,grants={},libraries=[]))
        return stamp
    return None


def expose(tx,u,rows=(),memories=(),notes=(),supports=None,times=None):
    key=space(u)
    saved=tx.get("workspace_scope",key)
    check(saved and saved["stamp"]==u["scope"],"stale")
    grants=dict(saved["grants"])
    libraries=set(saved.get("libraries",[]))
    for r in rows:
        grants["source/"+r["id"]]=r["approval"]
        libraries.add(r["kb"])
    if memories:
        items=tx.get("memory",u["subject"],{})
        for entry in memories:
            k=entry["id"]
            check(items[k]["approved_until"]>now(),"stale")
            grants["memory/"+k]=items[k]["digest"]
    for k,t in (times or {}).items():
        if t.get("timeline"):
            grants["time/"+k]=tx.get("time_grant",k)["id"]
    for k,note in notes:
        grants["note/"+k]=digest(note)
    for version,grant in (supports or {}).items():
        grants["practice/"+version]=grant
    if grants!=saved["grants"]:
        tx.put("workspace_scope",key,dict(saved,grants=grants,libraries=sorted(libraries)))


def authorized(tx,token,role):
    u=identify(tx,token,role)
    if u["domain"]=="org" and role!="panel":
        check(u["scope"] and u["scope"]==scope(tx,u),"stale")
    return u


def compare_versions(native, s, row, old):
    def text(r):
        for cid in r["order"]:
            rev = r["chunks"][cid]
            c = native.chunk(s, r["kb"], r["doc"], cid)
            check([c["content_revision"], digest(c["content"])] == rev, "stale")
            yield from c["content"].splitlines()
    return list(difflib.unified_diff(list(text(old)) if old else [], list(text(row)),
                                     fromfile="previous", tofile="upload", lineterm=""))
