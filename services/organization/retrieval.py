"""Remote reads never hold an organization transaction. Commit only after a fresh grant check."""
from . import wisdom,insight,ontology,practice
from .store import uid,check,digest,now,Denied
from .governance import authorized,visible,expose,space,scope


from contextlib import contextmanager
import re


@contextmanager
def phase(stage):
    """Internal categories only. Never retain arguments or disclose grant state."""
    try:
        yield
    except Denied as exc:
        if exc.stage=="unspecified":
            exc.stage=stage
        raise


def ref_shape(value):
    if not isinstance(value,str) or not value.strip():
        return "missing"
    if re.fullmatch(r"R_[\w-]{30}",value):
        return "issued_shape"
    if re.fullmatch(r"\[?XZ-[\w-]{18}\]?",value):
        return "citation_shape"
    if re.fullmatch("[0-9a-f]{14}",value):
        return "source_shape"
    if re.fullmatch("[0-9a-f]{16}",value):
        return "branch_or_set_shape"
    if re.fullmatch("[0-9a-f]{20}",value):
        return "concept_shape"
    return "other_shape"


def memory_items(tx, native, u, model=False, receipts=None):
    subject = u["subject"]
    if receipts is None:
        receipts = tx.get("memory", subject, {})
    if model:
        receipts={k:v for k,v in receipts.items() if v.get("approved_until",0)>now()}
    if not receipts:
        return []
    rows = native.memory(subject,receipts)
    items = []
    for key, receipt in receipts.items():
        r = rows.get(key)
        if (r and str(r["tenant_id"]) == str(u["tenant"]) and r.get("subject_id")
                and digest([r["subject_id"], r["content"]]) == receipt["digest"]):
            if not model or receipt.get("approved_until", 0) > now():
                items.append(dict(id=key, text=r["content"]))
        elif model:
            raise Denied("stale")
    return items


def source(row, cid):
    return dict(resource_id=row["resource"], version=row["version"], chunk_id=cid,
                revision=row["chunks"][cid][0], as_of=now(), kind=row["kind"])


def source_key(row,cid):
    # Stable across expiring references. No authorization or lookup by this display key.
    if row.get("anchor_schema")!=2:
        return digest([row["resource"],row["version"],cid,row["chunks"][cid]])[:14]
    # A new physical ID cannot make two different passages equivalent.
    return digest([row["resource"],row["version"],row["original"],row["order"].index(cid),
                   row["chunks"][cid][1]])[:14]


def reference_token(tx,u,row,cid,batch):
    # One handle per section per result, including alternate routes to the same source.
    cache=tx.__dict__.setdefault("_response_handles",{})
    key=(u["subject"],u["workspace"],u["epoch"],u["scope"],row["id"],row.get("approval"),cid)
    if key in cache:
        return cache[key]
    ref = "R_"+uid()
    cache[key]=ref
    ticket=dict(member=u["subject"],epoch=u["epoch"],domain=u["workspace"],stamp=u["scope"],version=row["id"],
                chunk=cid,expiry=now()+600,approval=row["approval"])
    if batch is not None:
        batch.append((ref,ticket))
    else:
        tx.put("reference",ref,ticket)
    return ref


def pointer(tx, u, row, cid, method, batch=None, notices=None):
    ref=reference_token(tx,u,row,cid,batch)
    return dict(ref=ref, source_key=source_key(row,cid), warning=wisdom.warning(tx,row["id"],notices), title=row["title"], kind=row["kind"], version=row["version"], method=method,
                effective=row["effective"],conditions=row.get("conditions",{}),
                section=row["order"].index(cid)+1,sections_count=len(row["order"]))


def current_reads(tx,u,deliveries):
    reads=tx.many("source_read",[t for d in deliveries.values() for t in d.get("reads",d["refs"])])
    live=visible(tx,u,True,[r["version"] for r in reads.values()])
    good={}
    for t,r in reads.items():
        row=live.get(r["version"])
        if (row and r["channel"]=="tool" and r["member"]==u["subject"] and r["epoch"]==u["epoch"]
            and r["workspace"]==u["workspace"] and row.get("approval")==r["approval"]
            and row["chunks"].get(r["chunk"])==r["revision"]):
            good[t]=r
    return good,live


def cited_experiences(tx,u,messages):
    """List only live, cited sources for the requested answer aliases. No transcript index."""
    check(isinstance(messages,list) and 0<len(messages)<=100 and
          all(isinstance(alias,str) and len(alias)==64 for alias in messages),"invalid")
    keys={digest([u["subject"],u["workspace"],u["epoch"],alias]):alias for alias in messages}
    rows=tx.many("delivery",keys)
    reads,live=current_reads(tx,u,rows)
    items=[]
    for k,alias in keys.items():
        row=rows.get(k)
        if not row or (row["member"],row["workspace"],row["epoch"])!=(u["subject"],u["workspace"],u["epoch"]):
            continue
        seen=set()
        for t in row["refs"]:
            if t not in reads:
                continue
            r=live[reads[t]["version"]]
            if r["kind"]!="experience" or r["author"]==u["subject"] or r["id"] in seen:
                continue
            seen.add(r["id"])
            items.append(dict(alias=alias,id=r["id"],version=r["version"],title=r["title"],at=row["at"]))
    return dict(items=items)


def reference(tx,u,ref):
    with phase("reference_missing"):
        check(isinstance(ref,str) and 0<len(ref)<=256)
        p=tx.get("reference",ref)
        check(p)
    with phase("reference_scope"):
        check(p["member"]==u["subject"] and p["epoch"]==u["epoch"] and p["domain"]==u["workspace"]
              and p.get("stamp",u["scope"])==u["scope"])
    with phase("reference_expired"):
        check(p["expiry"]>now(),"stale")
    with phase("reference_version"):
        r=visible(tx,u,True,[p["version"]]).get(p["version"])
        check(r and p["approval"]==r["approval"],"stale")
    return r,p["chunk"]


def verify(org,u,kbs):
    with phase("native_identity"):
        org.wk.verify(u)
    with phase("native_library"):
        for kb in kbs:
            org.wk.readable(u["subject"],kb)


def evidence_use(row):
    """Describe the actual record. This is not a relevance score or an instruction to accept it."""
    if row["kind"]=="policy":
        return "现行制度。按适用对象、条款和生效范围核实义务。"
    if row["kind"]=="experience":
        origin=wisdom.LEVELS.get(row.get("conditions",{}).get("evidence_level"),"经验记录")
        return origin+"。适用条件只限定此做法，不增加岗位或制度要求。"
    return "参考材料。正式决定须核对相应凭证。"


def lookup(org,token,name,a):
    with org.db.read() as tx:
        with phase("member_session"):
            u=authorized(tx,token,"mcp")
            check(u["domain"]=="org")
        if name=="search":
            rows=visible(tx,u)
            complete=tx.complete_practices
            term_index=tx.term_index
            generation=tx.get("epoch","catalog",0)
        else:
            row,cid=reference(tx,u,a["ref"])
            if name=="impact":
                rows=visible(tx,u)
                seq=tx.get("epoch","outbox",0)
                ready=tx.get("cursor","neo",0)==seq
                neighbors=insight.nearby(tx,row,rows,u["subject"])
    s=u["subject"]
    if name=="search":
        docs={}
        for r in rows.values():
            if not a.get("kind") or r["kind"]==a["kind"]:
                docs.setdefault(r["kb"],{})[r["doc"]]=r
        if not docs:
            with org.db.read() as tx:
                authorized(tx,token,"mcp")
            return dict(status="empty",items=[],more=False,graph_configured=False,graph_degraded=False,
                scope="no_visible_material" if not rows else "no_visible_kind",
                guidance=("本次可查的组织资料为空。改词、翻页和查目录共用此范围。可说明材料不足，请用户提供可用来源，不能推断其他范围。"
                          if not rows else "当前可查范围内没有该类资料。其他类型不可代替，若需此类凭证可直接说明缺口。"))
        org.wk.verify(u)
        hits=[]
        degraded=False
        for kb,doc,part,how in org.wk.discover(s,docs,a["query"],a.get("entity",""),count=a.get("match_count",30)):
            if how=="unavailable":
                degraded=True
            elif kb in docs and doc in docs[kb]:
                hits.append((docs[kb][doc],part,how))
        page=a.get("page",1)
        page_size=a.get("page_size",30)
        selected,touched,more=insight.shortlist(rows,hits,page,page_size)
        leads,term_more=ontology.lookup(term_index,rows,a,{(h["row"]["id"],h["cid"]) for h in selected})
        touched.update({r["id"]:r for r,_,_ in leads})
        # Additional pointers never replace native hits or cause an extra model/search round trip.
        link_page=a.get("link_page",1)
        check(type(link_page) is int and link_page>=1,"invalid_page")
        seeds={h["row"]["id"]:h["cid"] for h in selected}
        for lead,chunk,_ in leads:
            seeds.setdefault(lead["id"],chunk)
        lateral,more_links=term_index.associations(rows,seeds,a.get("kind"),link_page,page_size)
        touched.update({r["id"]:r for r,_,_,_ in lateral})
        extras=insight.other_scenarios(selected,hits,a["query"]) if page==1 else []
        touched.update({r["id"]:r for r,_,_ in extras})
        # Reuse the already-authorized directory for literal title corroboration.
        # Never replace semantic hits or narrow the graph to this name.
        term=a.get("entity","").strip() if page==1 else ""
        named=[]
        in_text=[]
        checked_all=False
        field_match=False
        if term:
            on_page={h["row"]["id"] for h in selected}|{r["id"] for r,_,_ in extras}
            candidates=(r for group in docs.values() for r in group.values() if term in r["title"])
            matched=False
            for r in candidates:
                matched=True
                if r["id"] not in on_page:
                    named.append(r)
                    if len(named)==3:break
            # Literal corroboration only. Keep all semantic candidates and routes.
            if not matched and not degraded and len(term)>=2:
                checked_all=True
                for group in docs.values():
                    for r in group.values():
                        if r["id"] not in complete:
                            checked_all=False
                        if r["kind"]=="experience" and any(
                                isinstance(v,str) and term in v
                                for k,v in r.get("conditions",{}).items() if k in wisdom.FIELDS):
                            field_match=True
                            if r["id"] not in on_page and len(in_text)<3:in_text.append(r)
            touched.update({r["id"]:r for r in named+in_text})
    elif name=="open":
        touched={row["id"]:row}
        verify(org,u,[row["kb"]])
        cid=a.get("section") or cid
        with phase("section_unknown"):
            check(cid in row["order"],"empty")
        with phase("native_chunk"):
            c=org.wk.chunk(s,row["kb"],row["doc"],cid)
            check(row["chunks"][cid]==[c["content_revision"],digest(c["content"])],"stale")
    else:
        verify(org,u,[row["kb"]])
        touched={r["id"]:r for r in [row]+[v[0] for v in neighbors]}
        routes=[]
        alternatives=[]
        page=a.get("transfer_page",1)
        route_page=a.get("route_page",1)
        contrast_page=a.get("contrast_page") or page
        check(all(type(p) is int and p>0 for p in (page,route_page,contrast_page)),"invalid_page")
        more_routes=False
        more_transfers=False
        analogues=[]
        if ready:
            try:
                if hasattr(org.graph,"alternatives"):
                    alternatives=org.graph.alternatives(row["id"],{r["id"]:r for r,_,_ in neighbors})
                if hasattr(org.graph,"routes"):
                    paths=org.graph.routes(row["id"],rows,page=route_page)
                else:
                    start=(route_page-1)*24
                    paths=[dict(chain=p,edges=[]) for p in org.graph.paths(row["id"],rows)[start:start+25]]
                more_routes=len(paths)>24
                paths=paths[:24]
                for route in paths:
                    chain=route["chain"]
                    if not chain or chain[0][0]!=row["id"] or not all(
                            k in rows and rows[k]["digest"]==d for k,d in chain):
                        continue
                    keys=[k for k,d in chain]
                    touched.update({k:rows[k] for k in keys})
                    routes.append(dict(keys=keys,edges=[
                        dict(type=t,source=keys.index(x),target=keys.index(y)) for t,x,y in route["edges"]]))
            except Exception:
                ready=False
                routes=[]
        contrasts=[]
        contrast_more=False
        contrast_failed=False
        if ready and hasattr(org.graph,"contrasts") and (row.get("conditions",{}).get("scenario") or row.get("assertions")):
            try:
                size=a.get("contrast_size",10)
                check(type(size) is int and 0<size<=500)
                found=org.graph.contrasts(row["id"],rows,contrast_page,size)
                contrast_more=len(found)>size
                topic=ontology.normal(row.get("conditions",{}).get("scenario"))
                endpoints=ontology.endpoints(row)
                for k,d in found[:size]:
                    v=rows.get(k)
                    if (v and v["digest"]==d and k!=row["id"] and
                        ((topic and ontology.normal(v.get("conditions",{}).get("scenario"))==topic) or
                         endpoints.intersection(ontology.endpoints(v)))):
                        contrasts.append(k)
                        touched[k]=v
            except Exception:
                contrast_failed=True
        # Optional lateral discovery must not make explicit provenance unavailable.
        original=insight.transfer(row)
        if ready and original and hasattr(org.graph,"transfers"):
            try:
                found=org.graph.transfers(row["id"],rows)
            except Exception:
                found=None
                analogues=None
            for k in found or []:
                other=rows.get(k)
                action=insight.transfer(other) if other else None
                if action and action[0]==original[0] and action[1]!=original[1]:
                    analogues.append(k)
            if analogues:
                width=a.get("contrast_size",10)
                check(type(width) is int and 0<width<=500,"invalid_page")
                more_transfers=len(analogues)>width*page
                analogues=analogues[(page-1)*width:page*width]
                touched.update({k:rows[k] for k in analogues})
    verify(org,u,{r["kb"] for r in touched.values()})
    with org.db.tx(member=s) as tx:
        with phase("commit_session"):
            current=authorized(tx,token,"mcp")
        check(all(current[k]==u[k] for k in ("subject","epoch","scope","workspace")),"stale")
        live=visible(tx,current,True,touched)
        check(all(k in live and all(live[k].get(f)==r.get(f) for f in ("digest","approval","doc","chunks"))
                  for k,r in touched.items()),"stale")
        if name!="search":
            reference(tx,current,a["ref"])
        targets=live
        if name=="search":
            wanted={h["row"]["id"] for h in selected}|{v["id"] for v,_,_ in leads}
            wanted.update(v["id"] for v,_,_,_ in lateral)
            targets={k:live[k] for k in wanted}
        outcomes,support=practice.collect(tx,current,targets)
        from .temporal import hints
        timeline=hints(tx,targets,support)
        def observation(k):
            time=timeline.get(k,{})
            if name=="search" and time.get("timeline"):
                time=dict(history_available=True)
            return dict(time,**({"practice":outcomes[k]} if k in outcomes else {}))
        expose(tx,current,live.values(),supports=support,times=timeline if name!="search" else None)
        if name=="search":
            items=[]
            notices=tx.many("improvement",[digest([hit["row"]["id"],"policy","reports"]) for hit in selected])
            refs=[]
            for hit in selected:
                r=hit["row"]
                item=pointer(tx,u,r,hit["cid"],hit["channels"][0],refs,notices)
                items.append(dict(item,**observation(r["id"]),resource=r["resource"],matched_sections=hit["matched_sections"],
                    channels=hit["channels"],family=hit["family"],potential_exception=insight.declared_exception(r)))
                if practice.method_status(r,outcomes.get(r["id"]),item["warning"]):
                    items[-1]["method_candidate"]="team-practice · 打开原文核对最新依据"
            context=insight.search_context(items,a["query"])
            handles={h["row"]["id"]:v["ref"] for h,v in zip(selected,items)}
            for v,chunk,_ in leads:
                if v["id"] not in handles:
                    handles[v["id"]]=reference_token(tx,current,v,chunk,refs)
            if lateral or link_page>1:
                bridges=[]
                for v,chunk,base,label in lateral:
                    key=v["id"]
                    handles[key]=reference_token(tx,current,v,chunk,refs)
                    hint=outcomes.get(key,{}).get("借鉴提示")
                    bridges.append(dict(title=v["title"],kind=v["kind"],version=v["version"],
                        via=source_key(live[base],seeds[base]),relation=label,ref=handles[key],
                        source_key=source_key(v,chunk),effective=v["effective"],
                        **({"check":hint} if hint else {}),
                        **({"exception":True} if insight.declared_exception(v) else {})))
                context.update(associations=bridges,link_page=link_page,more_links=more_links)
            common=ontology.synthesis(live,handles)
            if common:
                context["method_families"]=common
            # State a complete scope only when every authorized version is actually present.
            # This is neither a semantic confidence score nor a demand to end the task.
            if (not degraded and rows and len(items)==len(rows)
                    and {h["row"]["id"] for h in selected}==rows.keys()
                    and tx.get("epoch","catalog",0)==generation):
                context["scope_note"]="本页已列出此刻模型有权查阅的全部组织版本。可直接读相关原文及分段。改词不会增加版本，反馈汇总不包含个人经历的具体经过。"
            # Describe the evidence actually searched, never enumerate hidden libraries.
            if tx.get("epoch","catalog",0)==generation:
                context["searched_kinds"]=sorted({r["kind"] for group in docs.values() for r in group.values()})
            if term:
                context["title_check"]="visible_match" if matched else "no_visible_title_match"
                if named:
                    context["named_titles"]=[dict(title=r["title"],source_key=source_key(r,r["order"][0]),
                         ref=reference_token(tx,current,live[r["id"]],r["order"][0],refs)) for r in named]
                if field_match:
                    context["literal_scope"]="visible_field_match"
                    if in_text:
                        context["named_practices"]=[dict(title=r["title"],source_key=source_key(r,r["order"][0]),
                             ref=reference_token(tx,current,live[r["id"]],r["order"][0],refs)) for r in in_text]
                    context["guidance"]="标题未含专名，但经验字段有匹配。打开相关候选原文核对对象。"
                elif checked_all and tx.get("epoch","catalog",0)==generation:
                    context["literal_scope"]="no_exact_name_in_visible_practices"
                    context["guidance"]="本次可查的全部经验标题及完整业务字段均已核对，无该专名原词。语义候选仍可按别名核对。"
                elif not matched:
                    context["guidance"]="本次可查范围的全部现行标题均未含该专名。正文仍可能有同义表达。不能推断撤回、权限或从未发生。"
            if extras:
                context["other_scenarios"]=[dict(scene=topic,source_key=source_key(r,cid),ref=reference_token(tx,current,live[r["id"]],cid,refs))
                                            for r,cid,topic in extras]
                context["candidate_set"]=digest([context["candidate_set"],sorted(
                    (r["resource"],r["version"],cid) for r,cid,_ in extras)])[:16]
            if leads or term_more:
                context["term_leads"]=[dict(detail,title=r["title"],source_key=source_key(r,cid),
                    ref=reference_token(tx,current,live[r["id"]],cid,refs),**observation(r["id"]))
                    for r,cid,detail in leads]
                context["more_terms"]=term_more
                context["guidance"]=context.get("guidance","")+"业务叫法可能多义，按对象和条件核对。"
            if refs:
                tx.insert_references(refs)
            has_hit=bool(items or named or in_text or leads)
            if degraded:
                context["availability"]="partial" if has_hit else "unavailable"
                if has_hit:
                    context["guidance"]=context.get("guidance","")+" 部分检索未完成，可用已核原文，不能宣称资料齐全。"
                else:
                    context["guidance"]="检索暂未完成，不能据此判断有无记录。交付可确认部分，标明需要补核的事项。"
            elif not has_hit:
                context["availability"]="no_match_on_page"
            if a.get("overview") and has_hit:
                context["view"]="概要。用 ref 深读，或以默认模式比较实践与限制。"
                items=[{k:v for k,v in item.items() if k in (
                    "ref","source_key","kind","title","version","effective","warning","potential_exception",
                    "method_candidate","history_available")} | {
                    "conditions":{k:v for k,v in item.get("conditions",{}).items()
                                  if k in ("scenario","applies_to","exceptions","limit","evidence_level")},
                    **({"check":item["practice"]["借鉴提示"]} if "借鉴提示" in item.get("practice",{}) else {})
                } for item in items]
                for lead in context.get("term_leads",[]):
                    summary=lead.pop("practice",{})
                    if "借鉴提示" in summary:
                        lead["check"]=summary["借鉴提示"]
            return dict(status="ok" if has_hit else ("unavailable" if degraded else "empty"),items=items,
                        more=more,page=page,page_size=page_size,graph_degraded=degraded,**context,
                        graph_configured=any(org.wk.capabilities.get(k,{}).get("semantic_graph") for k in docs))
        if name=="open":
            citation=wisdom.receipt(tx,u,row,cid,"tool")
            day=a.get("known_on")
            notes=[] if day else insight.approved_notes(tx,u,row,cid)
            expose(tx,current,notes=notes)
            supplements=[dict(kind="同事补充，待核对" if note["exception"] else "同事补充",
                              text=note["text"]) for _,note in notes]
            claims=[{k:v for k,v in edge.items() if k!="chunk"} for edge in ontology.claims(row) if edge["chunk"]==cid]
            details=observation(row["id"])
            if day:
                from .temporal import known_on
                snapshot=known_on(details,day)
                if details.get("history_status") and not details.get("timeline"):
                    snapshot["history_status"]=details["history_status"]
                details=dict(snapshot,source_scope="只有时间记录按当时筛选。原文、条件、关联与提示均为当前信息，不能证明当时已知。")
            if not day:
                method=practice.method_card(row,outcomes.get(row["id"]),
                    wisdom.warning(tx,row["id"]) or any(n["exception"] for _,n in notes),"["+citation+"]")
                if method:
                    details["method_card"]=method
            return dict(status="ok",kind=row["kind"],ref=a["ref"],**({"business_relations":claims} if claims else {}),source_key=source_key(row,cid),supplements=supplements,**details,
                        evidence_use=evidence_use(row),
                        has_basis=any(e["type"] in ("BASED_ON","USES","IMPLEMENTS") for e in row.get("links",[])),
                        text=c["content"],warning=wisdom.warning(tx,row["id"]),sections=row["order"],
                 sources=[source(row,cid)],citation="["+citation+"]",title=row["title"],conditions=row.get("conditions",{}),
                 effective=row["effective"],section=row["order"].index(cid)+1)
        if tx.get("epoch","outbox",0)!=seq or not ready:
            alternatives=[]
        candidates=[dict(pointer(tx,u,v,v["order"][0],reason),relation=label,
                         graph_confirmed=v["id"] in alternatives and reason=="same_method") for v,label,reason in neighbors]
        if not ready or tx.get("epoch","outbox",0)!=seq or tx.get("cursor","neo",0)!=seq:
            return dict(status="pending_review",candidates=candidates)
        # A verified edge should lead directly to its original without guessing a
        # new search term. Share one short-lived handle per node, never its store ID.
        handles={row["id"]:a["ref"]}
        handles.update({v["id"]:item["ref"] for (v,_,_),item in zip(neighbors,candidates)})
        additions=[]
        for route in routes:
            nodes=[]
            for k in route.pop("keys"):
                v=live[k]
                if k not in handles:
                    handles[k]=pointer(tx,current,v,v["order"][0],"lineage",additions)["ref"]
                nodes.append(dict(**observation(k),title=v["title"],version=v["version"],ref=handles[k],
                                  source_key=source_key(v,cid if k==row["id"] else v["order"][0])))
            route["nodes"]=nodes
        transfers=[]
        for k in analogues or []:
            v=live[k]
            if k not in handles:
                handles[k]=pointer(tx,current,v,v["order"][0],"transfer",additions)["ref"]
            transfers.append(dict(**observation(k),ref=handles[k],source_key=source_key(v,v["order"][0]),title=v["title"],version=v["version"],
                                  scene=v["conditions"]["scenario"],potential_exception=insight.declared_exception(v),
                                  relation="同一做法用于其他场景，需打开核对差异，不能当作本场景实证"))
        comparisons=[]
        for k in contrasts:
            v=live[k]
            if k not in handles:
                handles[k]=reference_token(tx,current,v,v["order"][0],additions)
            comparisons.append(dict(ref=handles[k],title=v["title"],source_key=source_key(v,v["order"][0]),
                    relation="涉及同类型同名对象，须核对范围与身份" if endpoints.intersection(ontology.endpoints(v)) else
                    "同场景，核对方法差异" if insight.method(v)!=insight.method(row) else "同法同场，核对条件再归纳",
                    **observation(k)))
        if additions:
            tx.insert_references(additions)
        return dict(status="ok",routes=routes,transfers=transfers,synthesis=ontology.synthesis(live,handles),contrasts=comparisons,more_contrasts=contrast_more,
                    contrast_unavailable=contrast_failed,**observation(row["id"]),
                    more_transfers=more_transfers,transfer_unavailable=analogues is None,paths=[v["nodes"] for v in routes],candidates=candidates,
                    limited=more_routes,more_routes=more_routes,route_page=route_page,max_hops=3)


def model_snapshot(org,token):
    """No WeKnora round trip for a clean context. Never assume an unknown context is clean."""
    with org.db.read() as tx:
        u=authorized(tx,token,"model")
        stamp=tx.get("workspace_scope",space(u)) if u["domain"]=="org" else None
        wanted={k[7:] for k in stamp["grants"] if k.startswith("memory/")} if stamp else set()
        items=tx.get("memory",u["subject"],{}) if wanted else {}
        items={k:items[k] for k in wanted}
    if stamp and stamp["grants"]:
        verify(org,u,stamp.get("libraries",u["libraries"]))
        if items:
            memory_items(None,org.wk,u,True,items)
    return stamp


def model_commit(tx,token,stamp):
    u=authorized(tx,token,"model")
    if u["domain"]=="org":
        check(stamp==tx.get("workspace_scope",space(u)),"stale")
    return u


def panel_read(org,token,parts,a):
    """Resolve references in short transactions; never wait on chunks while holding a write lock."""
    delivery=parts[0]=="deliveries"
    with org.db.read() as tx:
        u=authorized(tx,token,"panel")
        s=u["subject"]
        refs={}
        if delivery:
            key,d=wisdom.delivery(tx,u,parts[1])
            reads,live=current_reads(tx,u,{key:d})
            for ref in d["refs"]+d.get("reads",[]):
                if ref in reads:
                    receipt=reads[ref]
                    r=live[receipt["version"]]
                    refs.setdefault((r["id"],receipt["chunk"]),(r,receipt["chunk"],ref))
        else:
            r=visible(tx,u,False,[parts[1]]).get(parts[1])
            check(r)
            cid=a.get("section") or r["order"][0]
            check(cid in r["chunks"])
            refs[r["id"]]=(r,cid,None)
    libs={r["kb"] for r,_,_ in refs.values()}
    verify(org,u,libs)
    texts={}
    for k,(r,cid,_) in refs.items():
        c=org.wk.chunk(s,r["kb"],r["doc"],cid)
        check(r["chunks"][cid]==[c["content_revision"],digest(c["content"])],"stale")
        texts[k]=c["content"]
    verify(org,u,libs)
    with org.db.tx(member=s) as tx:
        u=authorized(tx,token,"panel")
        live=visible(tx,u,delivery,[r["id"] for r,_,_ in refs.values()])
        from .temporal import hints
        times=hints(tx,visible(tx,u,True,live))
        sources=[]
        for item,(prior,cid,ref) in refs.items():
            k=prior["id"]
            r=live.get(k)
            if delivery and (not r or r.get("approval")!=prior.get("approval")):
                continue
            check(r and r["digest"]==prior["digest"] and r["chunks"]==prior["chunks"],"stale")
            notes=insight.discussion(tx,u,r,cid)
            if not delivery:
                receipt=wisdom.receipt(tx,u,r,cid,"panel")
                return dict(**times.get(k,{}),text=texts[k],sections=r["order"],receipt=receipt,**notes,
                    feedback=wisdom.feedback_state(wisdom.latest(tx,s,r["id"],"reading")))
            wisdom.verify_read(tx,u,ref,live,"tool")
            sources.append(dict(**times.get(k,{}),id=k,warning=wisdom.warning(tx,k),title=r["title"],kind=r["kind"],digest=r["digest"],
                author=r["author"]==s,version=r["version"],receipt=ref,text=texts[item],cited=ref in d["refs"],section=r["order"].index(cid)+1,
                conditions=r.get("conditions",{}),feedback=wisdom.feedback_state(wisdom.latest(tx,s,k,key)),
                **notes,**insight.state(tx,u,r,key)))
        return dict(sources=sources)
