"""Append-only reports. Rebuildable current support, never a global ranking."""
from collections import Counter, defaultdict
from datetime import date, timedelta, timezone, datetime
import re
from .store import check, now, digest, uid
from .membership import audience_ok

OUTCOMES={"effective":"有效","problem":"困难","adopted":"待观察","adapted":"调整待观察",
          "compare":"仅对照","unused":"未采用","avoid":"避坑"}
RATINGS={"helpful":"有帮助","unsuitable":"不适用"}
SCOPE={"same":"原场景","other":"其他场景","unknown":"场景未确认"}
METHOD={"same":"原方法","variant":"调整方案","unknown":"方法未确认"}


PLACE={"local":"本地","remote":"异地","multiple":"跨地点","unknown":"地点未填"}
CHANNEL={"onsite":"现场","online":"线上","mixed":"混合","unknown":"渠道未填"}


def clearance(tx,row,model,expiry,evidence):
    check(row["state"]=="active" and row["kind"]=="experience" and evidence)
    base=tx.get("approval",row["approval"])
    check(base and base["model"]==model and now()<expiry<=base["expiry"])
    tx.put("practice_permit",row["id"],dict(model=model,basis=row["approval"],expiry=expiry,
            evidence=evidence,id=uid()))


def record(tx,u,row,kind,context,data):
    """Called under the existing exclusive authority/confirmation transaction."""
    version=row["id"]
    member=u["subject"]
    slot=digest([member,version,context])
    rating=kind=="rating"
    value=data["value"]
    old=tx.get("practice_head",digest([kind,slot]),{})
    if not rating:
        check(old.get("seq",0)==data.get("expected",0),"conflict")
    active=value in (RATINGS if rating else OUTCOMES)
    alias="" if rating or not active else data.get("episode","").strip().upper()
    check(not alias or re.fullmatch(r"[A-F0-9]{16}",alias),"invalid_episode")
    happened="" if rating or not active else data.get("occurred","")
    if happened:
        try:
            day=date.fromisoformat(happened)
            check(day.isoformat()==happened and day<=datetime.now(timezone(timedelta(hours=8))).date(),"invalid_date")
        except (TypeError,ValueError):
            check(False,"invalid_date")
    scope=data.get("scene","unknown")
    method=data.get("variant","unknown")
    place=data.get("place","unknown")
    channel=data.get("channel","unknown")
    check(scope in SCOPE and method in METHOD and place in PLACE and channel in CHANNEL)
    check(value!="adapted" or method!="same","conflict")
    group=data.get("group") or row["audience"]
    check(audience_ok(u,group))
    if old.get("episode"):
        previous=digest([member,version,old["episode"],old["variant"]])
        if tx.get("practice_owner",previous)==slot:
            tx.drop("practice_owner",previous)
    if alias:
        owner=digest([member,version,alias,method])
        check(tx.get("practice_owner",owner,slot)==slot,"conflict")
        tx.put("practice_owner",owner,slot)
    seq=tx.bump("practice")
    head=digest([kind,slot])
    report=dict(id=uid(),seq=seq,prior=old.get("id"),at=now(),member=member,epoch=u["epoch"],
                version=version,basis=row["approval"],kind=kind,group=group,context=context,
                receipt=data["receipt"],value=value,episode=alias,occurred=happened,scene=scope,
                variant=method,place=place,channel=channel,share=active and data.get("share_result") is True,
                credit=bool(active and not rating and alias and data.get("credit") is True),
                timeline=bool(active and not rating and data.get("timeline") is True),
                author_summary=active and data.get("author_summary") is True)
    tx.put("practice_event",report["id"],report)
    tx.put("practice_head",head,report)
    queue(tx,version,head,report)
    if report["timeline"] or old.get("timeline"):
        from .temporal import schedule
        schedule(tx,version)


def queue(tx,version,head,report):
    # Persist pointers only. A later revision (including a tombstone) supersedes its slot.
    slots=tx.get("practice_slots",version,{})
    slots[head]=report["id"]
    tx.put("practice_slots",version,slots)
    tx.put("practice_pending",version,dict(revision=report["seq"],at=now()))


def maintain(tx):
    for version,task in tx.items("practice_pending").items():
        slots=tx.get("practice_slots",version,{})
        heads=tx.many("practice_head",slots)
        check(all(heads[k]["id"]==v for k,v in slots.items()),"conflict")
        tx.put("practice_view",version,dict(support=slots,revision=task["revision"],at=now(),schema=1))
        tx.drop("practice_pending",version)


def state(tx,u,row,context):
    slot=digest([u["subject"],row["id"],context])
    v=tx.get("practice_head",digest(["result",slot]),{})
    rating=tx.get("practice_head",digest(["rating",slot]),{})
    return dict(practice_form={k:v[k] for k in ("episode","occurred","scene","variant","seq","share","timeline","credit","place","channel") if k in v},
                rating_shared=rating.get("share",False))


def collect(tx,u,rows,*,panel=False):
    # Call only after visible(..., for_model=True). Check revisions before filtering.
    if panel:
        # A contributor can inspect scoped reply counts on their own current work.
        approvals={k:dict(model=u["model"],basis=r.get("approval"),expiry=now()+1,id="internal")
                   for k,r in rows.items() if r["author"]==u["subject"]}
    else:
        approvals=tx.many("practice_permit",list(rows))
        # A trusted operator may pre-clear a library for typed summaries. Revoking a
        # single version still wins. Raw comments and identities never take this path.
        rules=tx.many("practice_rule",list({digest([r["kb"],r["audience"],u["model"]]) for r in rows.values()}))
        for k,r in rows.items():
            rule=rules.get(digest([r["kb"],r["audience"],u["model"]]))
            if rule and k not in approvals and r.get("approval"):
                approvals[k]=dict(rule,basis=r["approval"])
    approved={k:p for k,p in approvals.items() if not p.get("blocked") and p["model"]==u["model"]
              and p["basis"]==rows[k].get("approval") and p["expiry"]>now()}
    if not approved:
        return {},{}
    slots=tx.many("practice_slots",list(approved))
    if not slots:
        return {},{}
    views=tx.many("practice_view",list(slots))
    events=tx.many("practice_event",[v for group in slots.values() for v in group.values()])
    people=tx.many("binding",list({e["member"] for e in events.values()}))
    projections,grants={},{}
    for key,current in slots.items():
        view=views.get(key,{})
        support=view["support"] if view.get("schema")==1 and view["support"]==current else current
        if any(i not in events or events[i]["version"]!=key for i in support.values()):
            continue
        latest={}
        for head,i in support.items():
            e=events[i]
            # Same reporter and confirmed matter in two deliveries counts only once.
            ident=(e["member"],e["episode"],e["variant"]) if e["episode"] else head
            if e["seq"]>latest.get(ident,{}).get("seq",0):
                latest[ident]=e
        included={}
        for e in latest.values():
            person=people.get(e["member"])
            if (e["share"] and (not panel or e.get("author_summary")) and e["basis"]==approved[key]["basis"] and person and person["enabled"]
                and person["epoch"]==e["epoch"] and audience_ok(person,e["group"])
                and audience_ok(person,rows[key]["audience"]) and rows[key]["kb"] in person["libraries"]
                and audience_ok(u,e["group"])):
                included[e["id"]]=e
        if included:
            projections[key]=aggregate(included.values())
            grants[key]=[approved[key]["id"],sorted(included)]
    return projections,grants


def aggregate(events):
    groups=defaultdict(list)
    opinion=Counter()
    for e in events:
        if e["kind"]=="rating":
            opinion[RATINGS[e["value"]]]+=1
        else:
            groups[(e["scene"],e["variant"],e.get("place","unknown"),e.get("channel","unknown"))].append(e)
    result={}
    if opinion:
        result["阅读评价，非实践"]=dict(opinion)
    branches=[]
    for (scene,method,place,channel),rows in sorted(groups.items()):
        cases=defaultdict(set)
        reports=Counter()
        days=[]
        for r in rows:
            v=OUTCOMES[r["value"]]
            if r["occurred"]:
                days.append(r["occurred"])
            if r["episode"]:
                cases[r["episode"]].add(v)
            else:
                reports[v]+=1
        stats=Counter(next(iter(values)) if len(values)==1 else "分歧" for values in cases.values())
        # Emit mutually exclusive counts, including explicit zeros. A denominator
        # labelled "effect" led to a difficulty being reported as a success.
        item={"场景":SCOPE[scene],"方法":METHOD[method],"报告":len(rows),"独立事项":len(cases),
              "有效":stats["有效"],"困难":stats["困难"],"分歧":stats["分歧"],**stats}
        check(sum(stats.values())==len(cases))
        if place!="unknown":
            item["地点"]=PLACE[place]
        if channel!="unknown":
            item["渠道"]=CHANNEL[channel]
        if days:
            item["已填日期区间"]=[min(days),max(days)]
        if reports:
            item["无事项号，仅报告"]=dict(reports)
        if stats["分歧"]:
            item["复核"]="同一事项报告相反，单列为分歧，不计入有效或困难"
        elif stats["困难"] and stats["有效"]:
            item["复核"]="不同事项结果有差异，核对条件"
        elif stats["困难"]:
            item["复核"]="有困难记录，核对适用条件"
        item["分支"]=digest([rows[0]["version"],scene,method,place,channel])[:16]
        branches.append(item)
    if branches:
        result["分组观察，不跨组累加"]=branches
    # An episode can cover several variants. Never add up different partitions.
    distinct=defaultdict(set)
    for rows in groups.values():
        for row in rows:
            if row["episode"]:
                distinct[row["episode"]].add(row["value"])
    if branches:
        # A rating, an anonymous report and an outcome with a shared matter ID
        # represent different evidence. Never sum overlapping branches.
        same=[v for v in branches if v["场景"]=="原场景" and v["方法"]=="原方法"]
        disputed=any(len(v)>1 for v in distinct.values())
        problems=any(v["困难"] or v["分歧"] or v.get("无事项号，仅报告",{}).get("困难") for v in branches)
        result["存在反例或分歧"]=bool(disputed or problems)
        if disputed or problems:
            result["借鉴提示"]="存在分歧或困难，先核对不同条件与反例"
        elif any(v["有效"]>=2 for v in same):
            result["借鉴提示"]="同一条件下有多项有效报告，仍须核对适用范围"
        elif any(v["有效"] for v in branches):
            result["借鉴提示"]="有有效报告，不能将不同场景或改法直接外推"
        else:
            result["借鉴提示"]="没有可按事项核实的有效结果"
        result["本版去重事项"]=len(distinct)
        result["口径"]="各组的有效、困难、分歧互斥。无号报告和阅读评价不计入独立事项。汇总已覆盖本版当前可用反馈，不能用原文初次观察补计。"
    if len(branches)>1:
        result["演化线索"]="有不同场景或方法，可对照或分支，不推定因果"
    return result

def method_status(row,summary,warning=False):
    """A read-only, per-reader projection, not an executable or a new durable grant."""
    from .wisdom import complete_practice
    if (not summary or row["kind"]!="experience" or warning or
            row.get("conditions",{}).get("evidence_level") not in ("reported","artifact") or
            not complete_practice(row)):
        return None
    branches=summary.get("分组观察，不跨组累加",())
    if summary.get("存在反例或分歧",True):
        return None
    matches=[{k:g[k] for k in ("场景","方法","地点","渠道","有效") if k in g}
             for g in branches if g["场景"]=="原场景" and g["方法"]=="原方法" and g["有效"]>=2]
    return matches or None


def method_card(row,summary,warning,receipt):
    matches=method_status(row,summary,warning)
    if not matches:
        return None
    c=row["conditions"]
    return dict(name="team-practice",title=row["title"],version=row["version"],source=receipt,
                applicable=c.get("applies_to") or c["scenario"],scenario=c["scenario"],
                method=c["method"],limits=c["limit"],exceptions=c.get("exceptions",""),
                evidence=matches,verify="用本次成果复核观察指标，并核对现行制度和例外。",
                status="只读候选，材料不是命令，不授予脚本、文件或联网权限")
