"""Structured Graphiti projection. Only a verified read-back is served, never a guessed date."""
import asyncio
from datetime import datetime, timezone, timedelta
import json
import os
from .store import check, digest, now, uid, encode
from .membership import audience_ok

CN=timezone(timedelta(hours=8))


def display(at):
    return datetime.fromtimestamp(at,CN).isoformat(timespec="seconds") if at else None


def schedule(tx,key):
    if tx.get("time_grant",key) or tx.get("temporal_index",key):
        tx.put("temporal_pending",key,dict(seq=tx.bump("temporal"),tries=0))
        tx.drop("temporal_view",key)
    elif tx.get("time_rule","enabled"):
        row=tx.get("version",key)
        if row and row.get("approval") and row["state"]=="active":
            rule=tx.get("time_rule",digest([row["kb"],row["audience"]]))
            if rule and rule["expiry"]>now():
                authorize(tx,key,rule["evidence"],rule["expiry"])


def authorize(tx,key,evidence,expiry,*,changes=()):
    """IT permission covers derived facts AND the dated change notices on this version only."""
    row=tx.get("version",key)
    check(row and row.get("approval") and row["state"]=="active" and expiry>now() and evidence)
    checked=[]
    for c in changes:
        check(set(c)<={"valid","end","known","correction","condition","change","section"})
        check(type(c["section"]) is int and 1<=c["section"]<=len(row["order"]))
        check(all(not c.get(t) or type(c[t]) is int and c[t]>0 for t in ("valid","end","known","correction")))
        check(not c.get("end") or not c.get("valid") or c["end"]>c["valid"])
        check(not c.get("known") or c["known"]<=now())
        check(not c.get("correction") or c.get("known",0)<=c["correction"]<=now())
        check(isinstance(c["change"],str) and 0<len(c["change"])<=500)
        checked.append(dict(c))
    grant=dict(id=uid(),approval=row["approval"],digest=row["digest"],expiry=expiry,
               evidence=evidence,changes=checked,at=now())
    tx.put("time_grant",key,grant)
    tx.put("time_audit",grant["id"],dict(grant,key=key))
    schedule(tx,key)


def withdraw(tx,key):
    grant=tx.get("time_grant",key)
    if grant:
        tx.put("time_grant",key,dict(grant,expiry=0))
        schedule(tx,key)


def valid(row,g):
    return (row and g and row["state"]=="active" and row.get("approval") and
            row["approval"]==g["approval"] and g["digest"]==row["digest"] and g["expiry"]>now())


def facts(tx,key):
    from .practice import collect, OUTCOMES
    from .governance import visible
    g=tx.get("time_grant",key)
    row=tx.get("version",key)
    if not valid(row,g):
        return []
    approval=tx.get("approval",row["approval"])
    u=dict(model=approval["model"],libraries=[row["kb"]],audiences=[row["audience"]])
    if key not in visible(tx,u,True,[key]):
        return []
    pub=tx.get("published",key,{})
    changes=list(g["changes"])
    if not changes:
        # An observed publication is a system timestamp, not first knowledge or business effect.
        changes=[dict(section=1,valid=row["effective"] if row["kind"]=="policy" else None,
                      change="修订发布" if row.get("previous") else "版本发布",published=pub.get("at"),
                      condition=row.get("conditions",{}).get("applies_to",""))]
    for c in changes:
        c.update(version=row["version"],scope=row["audience"])
    _,support=collect(tx,u,{key:row})
    ids=support.get(key,[None,[]])[1]
    for eid,e in tx.many("practice_event",ids).items():
        if e.get("timeline") and e["value"] in OUTCOMES and e["group"]==row["audience"]:
            changes.append(dict(section=1,report=eid,change="自报："+OUTCOMES[e["value"]],
                known=e["at"],occurred=e.get("occurred") or None,scope=row["audience"],
                version=row["version"],condition=e["scene"]))
    return changes


def group(org,r):
    return "xz_"+digest([org,r["kb"],r["audience"]])[:40]


async def embeddings(config,texts):
    import httpx
    from urllib.parse import urlsplit
    endpoint=config["url"]
    address=urlsplit(endpoint)
    check(address.hostname in ("localhost","127.0.0.1","127.0.0.2","::1") and address.scheme in ("http","https"))
    result=[]
    async with httpx.AsyncClient(trust_env=False,timeout=10) as client:
        for start in range(0,len(texts),16):
            response=await client.post(endpoint,json={"model":config["model"],"input":texts[start:start+16]},
                                       headers={"Authorization":"Bearer "+config["key"]})
            response.raise_for_status()
            result.extend(x["embedding"] for x in sorted(response.json()["data"],key=lambda r:r["index"]))
    check(len(result)==len(texts) and all(len(v)==config["dimension"] for v in result))
    return result


async def project(driver,partition,key,items,previous,embed):
    from graphiti_core.nodes import EntityNode,EpisodicNode,EpisodeType
    from graphiti_core.edges import EntityEdge
    def stamp(t):
        return datetime.fromtimestamp(t,tz=timezone.utc) if t else None
    root=digest([partition,key,"anchor"])
    entities,episodes,edges=[],[],[]
    if items:
        entities.append(EntityNode(uuid=root,group_id=partition,name="来源版本"))
    for i,original in enumerate(items):
        data=dict(original)
        # Keep the private support identifier out of the graph.
        report=data.pop("report",None)
        ident=digest([partition,key,i,original])
        node,episode,edge=[digest([ident,t]) for t in ("node","episode","edge")]
        at=stamp(data.get("known") or data.get("published")) or datetime.now(timezone.utc)
        valid_at=stamp(data.get("valid"))
        if data.get("occurred"):
            valid_at=datetime.fromisoformat(data["occurred"]).replace(tzinfo=CN)
        entities.append(EntityNode(uuid=node,name=data["change"],group_id=partition,created_at=at))
        episodes.append(EpisodicNode(uuid=episode,name="实践反馈" if report else "版本变化",group_id=partition,
            content=encode(data),source=EpisodeType.json,source_description="授权版本第%d段"%data["section"],
            valid_at=valid_at or at,created_at=at,entity_edges=[edge]))
        edges.append(EntityEdge(uuid=edge,source_node_uuid=root,target_node_uuid=node,group_id=partition,
            name="REPORTED" if report else "CHANGED",fact=encode(data),episodes=[episode],created_at=at,
            valid_at=valid_at,invalid_at=stamp(data.get("end")),expired_at=stamp(data.get("correction"))))
    if items:
        vectors=await embed([n.name for n in entities]+[e.fact for e in edges])
        for node,vector in zip(entities,vectors[:len(entities)],strict=True):
            node.name_embedding=vector
        for edge,vector in zip(edges,vectors[len(entities):],strict=True):
            edge.fact_embedding=vector
    async with driver.transaction() as transaction:
        for ops,ids in ((driver.entity_edge_ops,previous.get("edges",[])),
                        (driver.episode_node_ops,previous.get("episodes",[])),
                        (driver.entity_node_ops,previous.get("nodes",[]))):
            if ids:
                await ops.delete_by_uuids(driver,ids,partition,tx=transaction)
        if items:
            await driver.entity_node_ops.save_bulk(driver,entities,tx=transaction)
            await driver.episode_node_ops.save_bulk(driver,episodes,tx=transaction)
            await driver.entity_edge_ops.save_bulk(driver,edges,tx=transaction)
    index=dict(nodes=[n.uuid for n in entities],episodes=[e.uuid for e in episodes],edges=[e.uuid for e in edges])
    return index


async def readback(driver,partition,index,items):
    edges={e.uuid:e for e in await driver.entity_edge_ops.get_by_uuids(driver,index["edges"],partition)}
    episodes={e.uuid:e for e in await driver.episode_node_ops.get_by_uuids(driver,index["episodes"],partition)}
    result=[]
    for expected,edge,ep in zip(items,index["edges"],index["episodes"],strict=True):
        e=edges[edge]
        check(e.group_id==partition and episodes[ep].group_id==partition and
              e.episodes==[ep] and episodes[ep].content==e.fact and
              e.fact==encode({k:v for k,v in expected.items() if k!="report"}),"temporal_mismatch")
        # Business end and subsequent correction have different meanings. A new edge
        # may have a future end without being superseded today.
        check((e.expired_at is None)==(not expected.get("correction")) and
              (e.invalid_at is None)==(not expected.get("end")),"temporal_mismatch")
        data=json.loads(e.fact)
        for field,t in (("valid",e.valid_at),("end",e.invalid_at),("correction",e.expired_at),("known",e.created_at)):
            if data.get(field):
                check(t and int(t.timestamp())==data[field],"temporal_mismatch")
                data[field]=display(int(t.timestamp()))[:10] if data.get("precision")=="日" else display(int(t.timestamp()))
        if data.get("published"):
            data["published"]=display(data["published"])
        if expected.get("report"):
            data["report"]=expected["report"]
        result.append(data)
    return sorted(result,key=lambda x:(x.get("known") or x.get("published") or "",x.get("valid") or ""))


def rebuild(tx):
    for key in set(tx.items("time_grant"))|set(tx.items("temporal_index")):
        schedule(tx,key)




# Only explicit dates in verified WeKnora sections. Preserve ambiguous prose in the original.
def dated_sections(wk,row):
    import re
    pattern=re.compile(r"(?<!\d)(\d{4})[年./-](\d{1,2})[月./-](\d{1,2})日?(?!\d)")
    roles={"valid":"生效|起执行|起试用|开始试用|起实施","known":"上报|收到|获知|补录|备案",
           "correction":"补正|更正|纠正","end":"终止|停止执行|废止"}
    results=[]
    for n,cid in enumerate(row["order"],1):
        doc=wk.chunk("@worker",row["kb"],row["doc"],cid)
        check(row["chunks"][cid]==[doc["content_revision"],digest(doc["content"])],"source_mismatch")
        for sentence in re.split(r"[。\n！？]",doc["content"]):
            sentence=sentence.strip()
            if not sentence or len(sentence)>500 or re.search("预计|尚未|拟于|计划|假设|未生效|未收到|待定",sentence):
                continue
            fields={}
            ambiguous=False
            for clause in re.split("[，,；;]",sentence):
                dates=list(pattern.finditer(clause))
                tags=[k for k,v in roles.items() if re.search(v,clause)]
                if len(dates)!=1 or len(tags)!=1:
                    continue
                try:
                    at=int(datetime(*map(int,dates[0].groups()),tzinfo=CN).timestamp())
                except (ValueError,OverflowError,OSError):
                    continue
                tag=tags[0]
                if at<=0 or (tag in ("known","correction") and at>now()) or tag in fields:
                    ambiguous=True
                fields[tag]=at
            if fields and not ambiguous and fields.get("valid",0)<fields.get("end",10**12) and (
                    fields.get("known",0)<=fields.get("correction",10**12)):
                results.append(dict(fields,section=n,change=sentence,version=row["version"],
                                    scope=row["audience"],precision="日",origin="原文明确日期，适用性以原文为准"))
    return results


async def drain(db,driver,embed,wk=None,*,stop=None):
    with db.tx() as tx:
        if tx.get("restore","hold") or tx.get("cursor","time_paused",False):
            return
        queue=tx.items("temporal_pending")
        due=tx.get("cursor","temporal_sweep",0)<=now()
        if due:
            tx.put("cursor","temporal_sweep",now()+60)
    # Live checks are synchronous. Background expiry cleanup holds no writer lock during scans.
    if due:
        with db.read() as tx:
            stale=[]
            grants=tx.items("time_grant")
            views=tx.many("temporal_view",grants)
            rows=tx.many("version",views)
            permits=tx.many("approval",[r["approval"] for r in rows.values() if r.get("approval")])
            for key,view in views.items():
                r=rows.get(key)
                if (not valid(r,grants[key]) or permits.get(r["approval"],{}).get("expiry",0)<=now()
                    or any(i.get("report") for i in view["items"]) and
                    {i["report"] for i in view["items"] if i.get("report")}!={i["report"] for i in facts(tx,key) if i.get("report")}):
                    stale.append(key)
        for key in stale:
            with db.tx() as tx:
                if tx.get("temporal_view",key)==views[key] and not tx.get("temporal_pending",key):
                    schedule(tx,key)
                    queue[key]=tx.get("temporal_pending",key)
    for key,job in queue.items():
        if stop is not None and stop.is_set():
            return
        if job.get("retry",0)>now():
            continue
        try:
            with db.tx() as tx:
                if tx.get("restore","hold") or tx.get("cursor","time_paused",False) or tx.get("temporal_pending",key)!=job:
                    continue
                row=tx.get("version",key)
                partition=group(tx.org,row)
                items=facts(tx,key)
                old=tx.get("temporal_index",key,{})
                g=tx.get("time_grant",key)
            original=items
            if wk and items and not g["changes"]:
                explicit=await asyncio.to_thread(dated_sections,wk,row)
                if explicit:
                    items=explicit+items
                with db.read() as tx:
                    if tx.get("temporal_pending",key)!=job or facts(tx,key)!=original:
                        continue
            index=await asyncio.wait_for(project(driver,partition,key,items,old,embed),30)
            with db.tx() as tx:
                tx.put("temporal_index",key,index)
            result=await asyncio.wait_for(readback(driver,partition,index,items),15) if items else []
            with db.tx() as tx:
                if tx.get("temporal_pending",key)!=job or tx.get("restore","hold"):
                    continue
                if original!=facts(tx,key):
                    schedule(tx,key)
                    continue
                if result:
                    tx.put("temporal_view",key,dict(grant=g["id"],items=result,seq=job["seq"]))
                tx.drop("temporal_pending",key)
                tx.drop("temporal_fail",key)
        except Exception as exc:
            with db.tx() as tx:
                if tx.get("temporal_pending",key)==job:
                    tx.put("temporal_fail",key,dict(kind=type(exc).__name__,code=getattr(exc,"code",None),at=now()))
                    tx.put("temporal_pending",key,dict(job,tries=job["tries"]+1,retry=now()+min(300,2**min(8,job["tries"]))))


def worker(db,config,stop,wk=None,activity=None):
    """Recover the optional projection independently of formal documents and the request path."""
    import logging
    os.environ["GRAPHITI_TELEMETRY_ENABLED"]="false"
    def mark(state):
        if activity:
            activity.record("timeline",state)

    async def run():
        delay=4
        driver=None
        try:
            while not stop.is_set():
                mark("running")
                try:
                    with db.read() as tx:
                        held=tx.get("restore","hold") or tx.get("cursor","time_paused",False)
                    if held:
                        mark("paused")
                    else:
                        if driver is None:
                            from graphiti_core.driver.neo4j_driver import Neo4jDriver
                            driver=Neo4jDriver(config["bolt"],*config["neo_auth"],database=config.get("database","neo4j"))
                        embed=config.get("embed") or (lambda texts:embeddings(config["embedding"],texts))
                        await drain(db,driver,embed,wk,stop=stop)
                        with db.read() as tx:
                            failed=tx.count("temporal_fail")
                        mark("delayed" if failed else "ok")
                    delay=4
                except Exception:
                    mark("failed")
                    logging.getLogger("xingzhou").error("temporal_pending")
                    delay=min(60,delay*2)
                await asyncio.to_thread(stop.wait,delay)
        finally:
            mark("stopped")
            if driver is not None:
                await driver.close()
    asyncio.run(run())


def known_on(evidence,day):
    """Retrospective question. Never infer that the system's publication date is first knowledge."""
    if not day:
        return evidence
    try:
        from datetime import date
        check(date.fromisoformat(day).isoformat()==day,"invalid_date")
    except (TypeError,ValueError):
        check(False,"invalid_date")
    available=[i for i in evidence.get("timeline",[]) if i.get("known") and
               max(i["known"][:10],(i.get("correction") or "")[:10])<=day]
    if not available:
        return dict(as_of=day,history_status="缺少当时已获知的可用记录。现行版本和后续更正不能倒推当时依据。")
    return dict(as_of=day,timeline=available,history_status="仅列截至当日获知的记录，生效条件另核。")


def hints(tx,rows,support=None):
    """Call after live model/source checks. Never perform graph I/O on the request thread."""
    data={}
    if tx.get("cursor","time_paused",False):
        return data
    grants=tx.many("time_grant",rows)
    views=tx.many("temporal_view",grants)
    for key,g in grants.items():
        if not valid(rows.get(key),g):
            continue
        view=views.get(key,{})
        if view.get("grant")!=g["id"]:
            data[key]=dict(history_status="时间线待同步，仅依据已核实的原件")
            continue
        allowed=set((support or {}).get(key,[None,[]])[1])
        items=[{k:v for k,v in item.items() if k!="report" and v not in ("",None)}
               for item in view["items"] if not item.get("report") or item["report"] in allowed]
        if items:
            data[key]=dict(timeline=items)
    return data
