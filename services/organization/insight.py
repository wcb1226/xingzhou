"""Views computed from authorized versions only. No parallel corpus or model."""
import re
import unicodedata
from collections import defaultdict
from .store import digest, check, now
from . import wisdom


def norm(value):
    return re.sub(r"[\W_]+","",unicodedata.normalize("NFKC",value or "").casefold())


def method(r):
    c=r.get("conditions",{})
    # Never join on last-mile excerpts. Truncated or ambiguous methods keep their own identity.
    text=c.get("method","")
    if not text or len(text)>=180 or r["kind"]!="experience":
        return r["resource"]
    return digest([r["kb"],r["audience"]," ".join(unicodedata.normalize("NFKC",text).split())])


def transfer(r):
    """An identical reported action can prompt a comparison across authorized scopes.
    Preserve punctuation and numbers. Avoid joining truncated descriptions and proposals.
    """
    c=r.get("conditions",{})
    raw=c.get("method") or ""
    scene=c.get("scenario") or ""
    if (r["kind"]!="experience" or c.get("evidence_level") not in ("reported","artifact")
            or not raw.strip() or not scene.strip() or max(len(raw),len(scene))>=180):
        return None
    return (" ".join(raw.split())," ".join(scene.split()))


def variation(r):
    c=r.get("conditions",{})
    return tuple(" ".join(unicodedata.normalize("NFKC",c.get(k,"")).split()) for k in ("scenario","applies_to","limit","exceptions"))


def declared_exception(r):
    # Only a structured field can attest to a stated exception. Let the reader
    # interpret outcomes, including negation, against the original.
    return bool((r.get("conditions",{}).get("exceptions") or "").strip())


def observation(r):
    c=r.get("conditions",{})
    # Identical text can travel between departments without proving an independent result.
    # Keep the originals, and distinguish changes of conditions or observations.
    if r["kind"]!="experience" or not c.get("method") or any(not isinstance(v,str) or len(v)>=180 for v in c.values()):
        return r["resource"]
    return (method(r),variation(r),c.get("observed_result",""),c.get("evidence_level",""))


def family(rows):
    # At most one independent report per original resource. Derived copies are not new trials.
    evidence={r["resource"] for r in rows if r.get("conditions",{}).get("evidence_level") in ("reported","artifact")
              and not any(x["type"]=="BASED_ON" for x in r["links"])}
    distinct={observation(r) for r in rows if r["resource"] in evidence}
    return dict(reports=len(evidence),distinct_descriptions=len(distinct),variants=len({variation(r) for r in rows}),
                check_exception=any(declared_exception(r) for r in rows))


def search_context(items,query):
    """Describe visible matches only. Lack of literal support is not a semantic veto."""
    if not items:
        return dict(match_basis="none",guidance="本页无可引用内容。仅凭空结果不能断言从未发生。")
    q=norm(query)
    literal=any(len(word)>=2 and word in q for item in items
                for word in (norm(item["title"]),norm(item["conditions"].get("scenario",""))))
    # Stable for a page of visible source versions despite new expiring refs.
    signature=digest(sorted((item["resource"],item["version"],item["section"]) for item in items))[:16]
    if literal:
        return dict(candidate_set=signature,match_basis="title_or_scenario_on_page",
                    guidance="标题或场景有字面匹配。这里已按当前可用版本筛选。")
    return dict(candidate_set=signature,match_basis="candidates_only",
                guidance="候选可能同义，也可能无关。more 仅表示还有候选。")


def other_scenarios(selected,hits,query):
    """Surface distinct scenarios already retrieved, without displacing evidence or exceptions."""
    def scene(row):
        return (row.get("conditions",{}).get("scenario") or "").strip()
    q=norm(query)
    if not selected or any(len(term)>=2 and term in q for v in selected
                          for term in (norm(v["row"]["title"]),norm(scene(v["row"])))):
        return []
    seen={scene(v["row"]) for v in selected}
    result=[]
    for row,cid,_ in hits:
        topic=scene(row)
        if (not topic or topic in seen or len(topic)>=180 or row["kind"]!="experience"
                or cid not in row["chunks"]):
            continue
        seen.add(topic)
        result.append((row,cid,topic))
        if len(result)==3:
            break
    return result


def shortlist(rows,hits,page,page_size):
    """Keep adapter order, group only sections from the same published version."""
    check(type(page) is int and page>=1 and type(page_size) is int and page_size>=1,"invalid_page")
    groups={}
    for r,cid,how in hits:
        k=r["id"]
        if k not in rows or cid not in r["chunks"]:
            continue
        item=groups.setdefault(k,dict(row=r,cid=cid,channels=[],matched_sections={}))
        if how not in item["channels"]:
            item["channels"].append(how)
        # Preserve every retrieval channel but count each authorized section once.
        # Avoid scanning the whole document again for each entity/keyword match.
        item["matched_sections"].setdefault(cid,None)
    ordered=list(groups.values())
    start=(page-1)*page_size
    result=ordered[start:start+page_size]
    pool=defaultdict(list)
    for item in ordered:
        r=item["row"]
        pool[method(r)].append(r)
    touched={}
    families={}
    for item in result:
        sections=item["matched_sections"]
        if len(sections)==1:
            # A single passage is common. Use native list lookup without a Python scan.
            try:
                item["matched_sections"]=[item["row"]["order"].index(item["cid"])+1]
            except ValueError:
                check(False,"stale")
        else:
            unresolved=len(sections)
            for i,cid in enumerate(item["row"]["order"],1):
                if cid in sections and sections[cid] is None:
                    sections[cid]=i
                    unresolved-=1
                    if not unresolved:break
            check(not unresolved,"stale")
            item["matched_sections"]=list(sections.values())
        group=method(item["row"])
        if group not in families:
            families[group]=family(pool[group])
            touched.update({r["id"]:r for r in pool[group]})
        item["family"]=families[group]
    return result,touched,len(ordered)>start+page_size


def nearby(tx,r,live,member):
    """Rank real version links before related methods. No hidden endpoints or full discussions."""
    links={}
    for pair in tx.relations([r["id"]]):
        ids=pair["keys"]
        if r["id"] in ids and all(k in live and live[k]["digest"]==pair["digests"][k] for k in ids):
            links[next(k for k in ids if k!=r["id"])]=pair["method"]
    topic=r.get("conditions",{}).get("scenario")
    target=method(r)
    # The indexes contain raw keys. Every endpoint must still be visible to this actor.
    for k in tx.by_topic.get((r["kb"],r["audience"],topic),()):
        if k in live and k!=r["id"]:
            links[k]="scenario"
    original=observation(r)
    for k in tx.by_method.get(target,()):
        if k in live and k!=r["id"] and original!=observation(live[k]):
            links[k]="same_method"
    result=[]
    declined={v["version"] for v in tx.items("extension_vote").values()
              if v["member"]==member and v["value"]=="off_topic" and v["at"]+30*86400>now()}
    for k,reason in links.items():
        other=live[k]
        if declared_exception(other):
            label="原记录列有例外，请核对适用条件"
        elif reason=="same_method":
            label="同一做法，条件不同" if variation(r)!=variation(other) else "同一做法的其他来源"
        elif reason=="scenario":
            label="相同场景的另一做法"
        else:
            label="相邻实践，相关性待查证"
        # Use personal feedback only for optional local ordering. Do not
        # attach a person's vote to any text sent to a model.
        result.append((other,label,reason))
    seen={observation(r)}
    choices=[]
    def preference(option):
        other,_,reason=option
        deferred=reason=="weknora" and other["id"] in declined and not declared_exception(other)
        return (deferred,reason!="same_method",-other["effective"])
    for option in sorted(result,key=preference):
        key=observation(option[0])
        if key in seen:
            continue
        seen.add(key)
        choices.append(option)
        if len(choices)>=4:
            break
    return choices


def discussion(tx,u,r,cid):
    s=u["subject"]
    notes=[v for v in tx.items("annotations").values() if v["version"]==r["id"] and v["chunk"]==cid
           and v["text"] and (v["member"]==s or v["shared"])]
    mine=tx.get("annotations",digest([s,r["id"],cid]),{})
    return dict(annotation={k:mine[k] for k in ("text","seq","shared","exception") if k in mine},
                comments=[dict(text=v["text"],exception=v["exception"]) for v in
                          sorted(notes,key=lambda x:-x["seq"]) if v["member"]!=s][:5],
                saved=bool(tx.get("bookmarks",digest([s,r["id"]]))))


def state(tx,u,r,context):
    from .practice import state as form
    return {**form(tx,u,r,context),**{bucket:tx.get(bucket,digest([u["subject"],r["id"],context]),{}).get("value","")
            for bucket in ("outcomes","extension_vote")}}


def respond(tx,u,r,action,a,internal,live):
    s=u["subject"]
    alias=a.get("delivery")
    if alias:
        key,delivery=wisdom.delivery(tx,u,alias)
        check(a["receipt"] in delivery.get("reads",delivery["refs"]))
        target,read=wisdom.verify_read(tx,u,a["receipt"],live,"tool")
    else:
        key="reading"
        target,read=wisdom.verify_read(tx,u,a["receipt"],internal,"panel")
    check(r["id"]==target["id"])
    base=[s,r["id"]]
    if action=="bookmark":
        check(type(a["saved"]) is bool)
        if a["saved"]:
            tx.put("bookmarks",digest(base),dict(version=r["id"],member=s))
        else:
            tx.drop("bookmarks",digest(base))
        return dict(saved=a["saved"])
    if action=="annotation":
        cid=read["chunk"]
        slot=digest([*base,cid])
        prior=tx.get("annotations",slot,{})
        check(prior.get("seq",0)==a.get("expected",0),"conflict")
        text=wisdom.clean(a["text"],600)
        tx.put("annotations",slot,dict(version=r["id"],chunk=cid,member=s,text=text,
            shared=a.get("shared") is True and bool(text),exception=a.get("exception") is True,
            seq=tx.bump("annotation"),at=now()))
        return discussion(tx,u,r,cid)
    check(alias and r["author"]!=s)
    allowed={"outcomes":{"","unused","adapted","avoid","compare","adopted","effective","problem"},
             "extension_vote":{"","useful","off_topic"},"exposure":{"viewed"}}
    value=a["value"]
    check(action in allowed and value in allowed[action])
    index=digest([*base,key])
    tx.put(action,index,dict(member=s,version=r["id"],context=key,value=value,at=now(),epoch=u["epoch"],
        author_summary=a.get("share_result") is True and a.get("author_summary") is True))
    if action=="outcomes":
        from .practice import record
        record(tx,u,r,"result",key,a)
        refresh_outcomes(tx,r,tx.items("outcomes").values())
    return state(tx,u,r,key)


def refresh_outcomes(tx,r,values):
    cutoff=now()-30*86400
    problems={v["member"] for v in values if v["version"]==r["id"] and
              v.get("author_summary") and v["value"]=="problem" and v["at"]>=cutoff}
    sid=digest([r["id"],"result","practice"])
    if len(problems)>=2:
        wisdom.signal(tx,r,"result","practice")
    elif tx.get("improvement",sid,{}).get("state")=="pending":
        tx.drop("improvement",sid)


def approved_notes(tx,u,row,cid):
    # A shared comment alone is never sufficient for model access.
    eligible=[(k,v) for k,v in tx.items("annotations").items() if v["version"]==row["id"] and
              v["chunk"]==cid and v["shared"] and v["text"] and v.get("until",0)>now()
              and v.get("approved_model")==u["model"] and v.get("basis")==row.get("approval")]
    eligible.sort(key=lambda item:(not item[1]["exception"],-item[1]["seq"]))
    return eligible[:2]
