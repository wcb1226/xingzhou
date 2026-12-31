"""Voluntary attribution. No dependency on model hints, popularity, graph degree or wallet writes."""
from collections import defaultdict
from fractions import Fraction
from .store import digest, check, now
from .governance import visible
from .membership import audience_ok
from .insight import method


def calculate(tx,rows,start,end):
    people=tx.items("binding")
    cases=defaultdict(list)
    for e in tx.items("practice_head").values():
        if not (e.get("credit") and e.get("episode") and start<=e["at"]<end and e["kind"]=="result"):
            continue
        r=rows.get(e["version"])
        b=people.get(e["member"])
        if (not r or not b or not b["enabled"] or b["epoch"]!=e["epoch"] or
            not audience_ok(b,r["audience"]) or r["kb"] not in b["libraries"] or e["group"]!=r["audience"]):
            continue
        cases[(r["kb"],e["group"],e["episode"])].append((e,r))
    results=[]
    pairs=set()
    for events in cases.values():
        if len({(e["value"],r["id"]) for e,r in events})!=1:
            continue
        e,r=min(events,key=lambda pair:pair[0]["seq"])
        if e["value"] not in ("effective","avoid"):
            continue
        sources={}
        todo=[r]
        while todo:
            origin=todo.pop()
            if origin["id"] in sources:
                continue
            sources[origin["id"]]=origin
            todo.extend(rows[l["key"]] for l in origin["links"] if l["type"]=="BASED_ON" and l["key"] in rows
                        and rows[l["key"]]["kind"]=="experience")
        authors={x["author"] for x in sources.values()}
        if any(a in {p["member"] for p,_ in events} or not people.get(a,{}).get("enabled") or
               not audience_ok(people[a],r["audience"]) or r["kb"] not in people[a]["libraries"] for a in authors):
            continue
        # An unconfirmed derivative cannot mint an independent method.
        lineage={("method",method(x)) for x in sources.values()}|{("source",x["resource"]) for x in sources.values()}
        pairs.update((e["member"],a,r["audience"]) for a in authors)
        results.append((e,r,authors,lineage))
    used=defaultdict(set)
    counts=defaultdict(set)
    points=defaultdict(Fraction)
    reasons=defaultdict(list)
    for e,r,authors,lineage in sorted(results,key=lambda x:x[0]["seq"]):
        member=e["member"]
        if used[member]&lineage or any((a,member,r["audience"]) in pairs for a in authors):
            continue
        used[member].update(lineage)
        counts[r["id"]].add(member)
        for a in authors:
            value=Fraction(1,len(authors))
            points[a]+=value
            reasons[a].append(dict(key=r["id"],points=str(value),reason="帮助避坑" if e["value"]=="avoid" else "采用有效"))
    return counts,points,reasons


def board(tx,u):
    rows=visible(tx,u,False)
    start,end=tx.get("finance","period",[0,now()+1])
    counts,points,why=calculate(tx,rows,start,end)
    def item(k):
        r=rows[k]
        return dict(id=k,title=r["title"],version=r["version"],condition=r.get("conditions",{}).get("limit",""),
                    digest=r["digest"],method=r.get("conditions",{}).get("method",""))
    ranking=[]
    previous=None
    for k in sorted(counts,key=lambda k:(-len(counts[k]),k)):
        total=len(counts[k])
        if total<3:
            continue
        if total!=previous:
            rank=len(ranking)+1
        previous=total
        ranking.append(dict(item(k),rank=rank,benefited=total))
    revised=[item(k) for k in sorted(rows,key=lambda k:-rows[k]["effective"])
             if rows[k]["kind"]=="experience" and rows[k].get("previous")]
    s=u["subject"]
    return dict(ranking=ranking,improved=revised[:10],points=str(points[s]),
                reasons=[dict(item(x["key"]),**x) for x in why[s]],period=[start,end])


def preview(tx,period,start,end,pool,cap,unit,base):
    """Recompute for corrections. Immutable revisions and integer rounding down. No disbursement."""
    check(start<end and period and all(type(x) is int and x>=0 for x in (pool,cap,unit,base)))
    people=tx.items("binding")
    rows={k:r for k,r in tx.items("version").items() if r["state"]=="active" and r["effective"]<=now()}
    from .governance import dependencies
    dependencies(rows,tuple(rows))
    _,points,_=calculate(tx,rows,start,end)
    wanted={s:min(Fraction(cap),unit*points[s]) for s,b in people.items() if b["enabled"]}
    ratio=min(Fraction(1),Fraction(pool)/sum(wanted.values())) if sum(wanted.values()) else Fraction(0)
    results={s:dict(points=str(points[s]),base=base,extra=int(n*ratio)) for s,n in wanted.items()}
    point=dict(period=period,start=start,end=end,pool=pool,cap=cap,unit=unit,base=base,results=results,
               left=pool-sum(x["extra"] for x in results.values()))
    key=digest(point)
    if not tx.get("reward_preview",key):
        tx.put("reward_preview",key,dict(point,prior=tx.get("reward_head",period)))
    tx.put("reward_head",period,key)
    return point
