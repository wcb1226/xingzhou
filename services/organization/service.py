from . import catalog
from . import wisdom, capture, insight, retrieval
from .governance import authorized, expose
from .membership import audience_ok, identify
from .store import uid, check, digest, now, Denied
from .governance import space, visible, activate, invalidate, enroll_version, compare_versions, scope


from .retrieval import memory_items, source_key, reference_token, pointer


resolve = retrieval.reference


class Organization:
    def __init__(self, db, wk, graph):
        self.db, self.wk, self.graph = db, wk, graph

    def begin_request(self,token,path,label,body,raw,simulation,reserve):
        job=capture.request_job(path,label,body)
        if job:
            return capture.begin_request(self,token,job,body,raw,simulation,reserve)
        if label not in ("conversation","session-title","compaction","auxiliary","personal-memory"):
            label="unclassified"
        if path=="/v1/chat/completions":
            label="processing"
        stamp=retrieval.model_snapshot(self,token)
        with self.db.tx() as tx:
            user=retrieval.model_commit(tx,token,stamp)
            if label=="personal-memory":
                check(path=="/anthropic/v1/messages" and user["domain"]=="org" and
                      user.get("memory_until",0)>now() and not body.get("tools"),"disabled")
            return reserve(tx,user,label),None

    def observe(self,token,body):
        with self.db.tx() as tx:
            u=identify(tx,token,"observer")
            citations=body.get("reads",body["citations"])
            check(isinstance(citations,list) and len(citations)>0 and all(isinstance(k,str) for k in citations))
            keys=[v["version"] for v in tx.many("source_read",citations).values()]
            return wisdom.observe(tx,u,body,visible(tx,u,True,keys))

    def invoke(self, token, name, args):
        if name in ("search","open","impact"):
            return retrieval.lookup(self,token,name,args)
        with self.db.read() as tx:
            u=authorized(tx,token,"mcp")
            stamp=tx.get("workspace_scope",space(u))
            libs=set(stamp["libraries"])
            if name=="changes":
                libs.update(r["kb"] for r in visible(tx,u).values())
                generation=tx.get("epoch","catalog",0)
            else:
                refs=args.get("based_on_refs",[]) if name=="distill" else []
                check(isinstance(refs,list))
                for ref in [*refs,*[args[x] for x in ("ref","other") if args.get(x)]]:
                    row,_=resolve(tx,u,ref)
                    libs.add(row["kb"])
        retrieval.verify(self,u,libs)
        with self.db.tx(member=u["subject"] if name=="changes" else None) as tx:
            u=authorized(tx,token,"mcp")
            check(stamp==tx.get("workspace_scope",space(u)),"stale")
            if name=="changes":
                check(generation==tx.get("epoch","catalog",0),"stale")
            return self._tool(tx,u,name,args)

    def compare_release(self,token,key,a,publish):
        # Both remote reads happen outside the organization write fence.
        def inputs(tx):
            u=identify(tx,token,"panel")
            r=tx.get("version",key)
            check(u.get("publisher") and r and r["kind"]!="experience" and r["state"]=="ready"
                  and audience_ok(u,r["audience"]) and r["kb"] in u["libraries"])
            if tx.get("drive_origin",key):
                from .drive import destinations
                check(u["domain"]=="org" and not tx.get("restore","hold") and u["scope"] and
                      scope(tx,u)==u["scope"] and destinations(tx,u).get(r["audience"])==r["kb"],"scope")
            old=tx.get("version",r["previous"]) if r["previous"] else None
            seq=tx.get("epoch","outbox",0)
            check(tx.get("cursor","neo",0)==seq,"pending_review")
            allowed=visible(tx,u,False) if old else {}
            check(not old or old["id"] in allowed,"stale")
            return u,r,old,seq,allowed
        with self.db.read() as tx:
            u,r,old,seq,allowed=inputs(tx)
        retrieval.verify(self,u,[r["kb"]])
        try:
            paths=self.graph.paths((old or r)["id"],allowed)
        except Exception:
            raise Denied("pending_review") from None
        paths=[[dict(title=allowed[k]["title"],version=allowed[k]["version"]) for k,_ in path]
               for path in paths if old and path and path[0][0]==old["id"] and
               all(k in allowed and allowed[k]["digest"]==d for k,d in path)]
        diff=compare_versions(self.wk,u["subject"],r,old)
        comparison=digest([diff,paths])
        retrieval.verify(self,u,[r["kb"]])
        with (self.db.tx() if publish else self.db.read()) as tx:
            actor,current,prior,rev,live=inputs(tx)
            check(actor==u and current==r and prior==old and rev==seq and live.keys()==allowed.keys(),"stale")
            if not publish:
                return dict(diff=diff,paths=paths,comparison=comparison,digest=r["digest"])
            check(a["digest"]==r["digest"] and a["comparison"]==comparison,"conflict")
            activate(tx,current)
            return self.confirmed(tx,u,["releases",key,"publish"],a,dict(status="active"))

    @staticmethod
    def confirmation(tx,u,p,a):
        check(a.get("confirm") is True and isinstance(a.get("request"),str) and 8<=len(a["request"])<=96)
        op=digest([u["subject"],u["epoch"],u["workspace"],a["request"]])
        previous=tx.get("confirmation",op)
        if previous:
            check(previous["payload"]==digest(["/".join(p),a]),"conflict")
        return op,previous

    def confirmed(self,tx,u,p,a,result):
        op,previous=self.confirmation(tx,u,p,a)
        check(not previous,"conflict")
        path="/".join(p)
        tx.put("confirmation",op,dict(subject=u["subject"],path=path,at=now(),payload=digest([path,a]),result=result))
        return result

    def _tool(self, tx, u, name, a):
        s = u["subject"]
        if name in ("feedback","assess"):
            r,cid=resolve(tx,u,a["ref"])
            if name == "assess":
                other, _ = resolve(tx, u, a["other"])
                check(other["id"]!=r["id"])
                a = dict(a, second=other["id"])
            else:
                check(r["kind"]=="experience" and r["author"]!=s)
                token=tx.get("opened",digest([s,u["workspace"],r["id"],"tool"]))
                wisdom.verify_read(tx,u,token,visible(tx,u,True,[r["id"]]),"tool")
            a = dict(a, target=r["id"])
        if name == "changes":
            return self.changes(tx, u, a["since"], a.get("topic", ""),a.get("known_on",""))
        check(name in ("distill","suggest","feedback","assess"))
        deps=[]
        if name=="distill":
            a=dict(a)
            # Active MCP drafts have model-supplied excerpts, not verified transcripts.
            quote=a.pop("report_quote","")
            check(isinstance(quote,str) and len(quote)<=4000,"unsupported")
            if a.get("evidence_level","proposal")!="proposal":
                check(a.get("evidence_level")=="reported" and quote.strip(),"unsupported")
                wisdom.grounded_claims(a,dict(method=[quote],observed_result=[quote]))
            elif a.get("observed_result"):
                raise Denied("unsupported")
            wisdom.practice(a)
            refs=a.pop("based_on_refs",[])
            check(isinstance(refs,list))
            for ref in refs:
                row,_=resolve(tx,u,ref)
                key=row["id"]
                token=tx.get("opened",digest([s,u["workspace"],key,"tool"]))
                wisdom.verify_read(tx,u,token,visible(tx,u,True,[key]),"tool")
                deps.append(key)
        check(all(isinstance(v,str) and len(v) <= 4000 for v in a.values()))
        if name == "suggest":
            check(a["kind"] in ("project","preference") and a["text"].strip())
        item = dict(member=s,workspace=u["workspace"],action=name,payload=a,at=now(),dependencies=deps,
                    revision=uid(),epoch=u["epoch"])
        if name=="distill" and deps:
            origins={k for k,v in tx.many("version",deps).items() if v["kind"]=="experience"}
            if origins:
                item["derivation"]="融合" if len(origins)>1 else "分支"
        key = digest(item)
        tx.put("draft", key, item)
        return dict(status="private_draft", id=key)

    def changes(self, tx, u, after, topic="",known_on=""):
        live = visible(tx,u)
        events=catalog.active_events(tx)
        page=[]
        for seq,key in events:
            if seq>after and key in live and topic in live[key]["title"]:
                page.append((seq,live[key]))
                if len(page)>20:
                    break
        from . import temporal,practice
        selection={r["id"]:r for _,r in page[:20]}
        times,support={},{}
        if u["audience"]=="mcp":
            _,support=practice.collect(tx,u,selection)
            meta=temporal.hints(tx,selection,support)
            times={k:temporal.known_on(meta.get(k,{}),known_on) for k in selection}
        expose(tx,u,selection.values(),times=times,supports={k:v for k,v in support.items() if times.get(k,{}).get("timeline")})
        changes=[]
        refs=[]
        for seq,r in page[:20]:
            item=dict(kind=r["kind"],sequence=seq,resource=r["resource"],version=r["version"],title=r["title"])
            if u["audience"]=="mcp":
                item["ref"]=reference_token(tx,u,r,r["order"][0],refs)
                item["source_key"]=source_key(r,r["order"][0])
            changes.append(dict(item,**times.get(r["id"],{})))
        if refs:
            tx.insert_references(refs)
        result=dict(status="ok",items=changes,more=len(page)>20,
                    since=changes[-1]["sequence"] if changes else after)
        if u["audience"]=="mcp" and not live:
            result.update(scope="no_visible_material",guidance="本次可查的组织资料为空，目录与搜索共用同一范围。可向用户说明缺少可核实材料。")
        elif u["audience"]=="mcp" and topic.strip() and after==0 and not changes:
            result["guidance"]="可见的现行发布目录中没有标题包含该原词。不能由此推断记录已撤回、未授权或从未发生。"
        elif u["audience"]=="mcp" and not topic.strip() and after==0 and result["more"]:
            result["guidance"]="这是整个可见目录按发布时间排列的第一页。只查某个对象时，用 topic 填写专名并从 since=0 开始即可查遍标题。需要按含义寻找做法时用 knowledge_search。"
        return result

    def host(self, token, path, a):
        parts=path.strip("/").split("/")
        if len(parts)==2 and parts[0]=="collab":
            from . import collaboration
            return collaboration.dispatch(self,token,parts[1],a)
        if path in ("me/task-end","me/wallet","me/balance"):
            from . import wallet
            with self.db.tx() as tx:
                u=identify(tx,token,"panel")
                if path=="me/task-end":
                    wallet.stop(tx,u,a["session"],a["task"])
                    return dict(status="ok")
                if path=="me/wallet":
                    return wallet.statement(tx,u,a["session"])
                _,old=self.confirmation(tx,u,parts,a)
                return old["result"] if old else self.confirmed(tx,u,parts,a,wallet.action(tx,u,a))
        if len(parts)==3 and (parts[0],parts[2]) in (("deliveries","sources"),("releases","read")):
            return retrieval.panel_read(self,token,parts,a)
        with self.db.read() as tx:
            u=identify(tx,token,"panel")
            s=u["subject"]
            mem=tx.get("memory",s,{}) if path in ("me/context","me/panel") else {}
            release=len(parts)==3 and parts[0]=="releases" and parts[2] in ("compare","publish")
            if release and parts[2]=="publish":
                _,previous=self.confirmation(tx,u,parts,a)
                if previous:
                    return previous["result"]
            libs=set(u["libraries"])
            # Broad panels still require complete visibility. A preference does not.
            if path in ("me/context","me/practice","me/capture/settings") or parts[:2]==["me","memory"]:
                libs=set()
                if path=="me/context" and a.get("pick"):
                    wanted=visible(tx,u,True,[a["pick"]]).get(a["pick"])
                    if wanted:
                        libs.add(wanted["kb"])
            elif len(parts)==3 and parts[0] in ("experiences","releases"):
                target=tx.get("version",parts[1])
                if target and target["kb"] in libs:
                    libs={target["kb"]}
            elif parts[:2]==["me","suggestions"] and a.get("choice")=="save":
                libs=set()
        if release:
            return self.compare_release(token,parts[1],a,parts[2]=="publish")
        if parts[:2]==["me","memory"] and len(parts)==4 and parts[-1]=="forget":
            return self.change_memory(token,parts,a)
        if parts[:2]==["me","suggestions"] and len(parts)==4 and parts[-1]=="decision" and a.get("choice")=="save":
            with self.db.read() as tx:
                d=tx.get("draft",parts[2])
            if d and d.get("action")=="suggest" and d["payload"]["kind"]=="preference":
                return self.change_memory(token,parts,a)
        source = None
        if len(parts)==3 and parts[0] in ("documents","policies") and parts[2]=="uploads" and "drive" in a:
            from .drive import read_publication
            check(not any(k in a for k in ("filename","file")), "invalid")
            # Receipt discovery is independent of the current folder, revision or source bytes.
            with self.db.read() as tx:
                actor = identify(tx,token,"panel")
                _,receipt = self.confirmation(tx,actor,parts,a)
            if receipt:
                retrieval.verify(self,actor,libs)
                with self.db.read() as tx:
                    actor = identify(tx,token,"panel")
                    from .drive import destinations
                    prior=receipt["result"]
                    r=tx.get("version",prior["id"])
                    check(r and actor["domain"]=="org" and r["author"]==actor["subject"]
                          and r["author_epoch"]==actor["epoch"] and r["digest"]==prior["digest"]
                          and destinations(tx,actor).get(r["audience"])==r["kb"],"scope")
                    return dict(prior,state=r["state"])
            source = read_publication(self,token,parts,a)
        preferences=[]
        if path not in ("me/capture/state","me/context") or mem or a.get("pick"):
            retrieval.verify(self,u,libs)
            if mem:
                preferences=memory_items(None,self.wk,u,path=="me/context",mem)
        context=self.db.read() if path in ("me/panel","me/capture/state","me/basis","me/review") else self.db.tx(member=s if path=="changes" else None)
        with context as tx:
            u=identify(tx,token,"panel")
            parts=path.strip("/").split("/")
            fresh=bool(u["scope"] and u["scope"]==scope(tx,u))
            if path in ("me/context","me/panel"):
                check(mem==tx.get("memory",s,{}),"stale")
            if path=="me/context":
                if fresh and preferences:
                    expose(tx,u,memories=preferences)
                selection=None
                if fresh and a.get("pick"):
                    live=visible(tx,u,True,[a["pick"]])
                    r=live.get(a["pick"])
                    if r:
                        check(r["kb"] in libs,"stale")
                        expose(tx,u,live.values())
                        selection=pointer(tx,u,r,r["order"][0],"user")
                return dict(epoch=u["epoch"],fresh=fresh,audiences=u["audiences"],selection=selection,
                            preferences=preferences if fresh else [],release=tx.get("epoch","release",0))
            if path=="me/review":
                check(fresh and u["domain"]=="org" and not tx.get("restore","hold"),"stale")
                return retrieval.cited_experiences(tx,u,a.get("messages"))
            if path=="me/basis":
                # Resolve selected IDs independently of pagination, never grant access by ID.
                keys=a.get("ids")
                check(isinstance(keys,list) and all(isinstance(k,str) for k in keys))
                live=visible(tx,u,False,keys)
                return dict(items=[wisdom.anchor(live[k]) for k in dict.fromkeys(keys) if k in live])
            if path=="me/capture/state":
                check(isinstance(a,dict),"stale")
                if not fresh:
                    check(a.get("messages") is not None or a.get("alias"),"stale")
                result=dict(capture=capture.settings(tx,u),audiences=[k for k in u["targets"] if audience_ok(u,k)])
                if a.get("messages"):
                    check(isinstance(a["messages"],list) and len(a["messages"])<=100)
                    keys={digest([s,u["workspace"],u["epoch"],alias]):alias for alias in a["messages"]}
                    rows=tx.many("delivery",keys)
                    reads,_=retrieval.current_reads(tx,u,rows)
                    def count(refs):
                        return len({reads[t]["version"] for t in refs if t in reads})
                    result["counts"]={keys[k]:count(d["refs"]) for k,d in rows.items()}
                    result["consulted"]={keys[k]:count(d.get("reads",d["refs"])) for k,d in rows.items()}
                if not fresh:
                    return dict(counts=result.get("counts",{}),consulted=result.get("consulted",{}),
                                aliases=[],drafts=[],audiences=[],capture={},stale=True)
                if not a.get("alias"):
                    result["aliases"]=[d["alias"] for d in tx.items("draft").values()
                         if d.get("alias") and d["action"]=="distill" and not d.get("kept") and capture.available(u,d)
                         and all(k in visible(tx,u,False,d.get("dependencies",[])) for k in d.get("dependencies",[]))
                         and (not d.get("basis_version") or d["basis_version"] in visible(tx,u,False,[d["basis_version"]]))]
                if a.get("alias"):
                    result["drafts"]=[dict(id=k,**d) for k,d in tx.items("draft").items()
                        if capture.available(u,d) and d.get("alias")==a["alias"] and d["action"]=="distill"
                        and (not d.get("basis_version") or d["basis_version"] in visible(tx,u,False))
                        and all(k in visible(tx,u,False) for k in d.get("dependencies",[]))]
                return result
            if path == "me/panel":
                internal=visible(tx,u,False)
                drafts = [dict(id=k, **r) for k,r in tx.items("draft").items()
                          if capture.available(u,r) and (not r.get("basis_version") or r["basis_version"] in internal)
                          and r.get("epoch")==u["epoch"] and all(dep in internal for dep in r.get("dependencies",[]))
                          and all(r["payload"][p] in internal for p in ("target","second") if p in r["payload"])]
                cleared=visible(tx,u)
                versions=catalog.load(tx)[0]
                page=a.get("page",1)
                term=a.get("term","")
                check(type(page) is int and page>0 and isinstance(term,str) and len(term)<=180)
                bookmarks={x["version"] for x in tx.items("bookmarks").values() if x["member"]==s}
                filtered=[(k,r) for k,r in versions.items() if (k in internal or (r["state"]!="active" and
                          (r["author"]==s or (u.get("publisher") and r["state"]=="ready"))
                          and audience_ok(u,r["audience"]) and r["kb"] in u["libraries"]))
                          and (not a.get("saved") or k in bookmarks) and term.casefold() in
                          (r["title"]+" "+str(r.get("conditions",{}))).casefold()]
                filtered.sort(key=lambda x:(-x[1]["effective"],x[0]))
                batch=filtered[(page-1)*25:page*25]
                counts=wisdom.summaries(tx,[k for k,v in batch if v["author"]==s and v["kind"]=="experience"])
                pairs=tx.relations(k for k,_ in batch)
                families={m:insight.family([internal[i] for i in tx.by_method[m] if i in internal])
                          for m in {insight.method(item) for k,item in batch if k in internal}}
                processing=tx.many("processing",[k for k,r in batch if r["author"]==s])
                notices=tx.many("improvement",[digest([k,"policy","reports"]) for k,_ in batch])
                opened=tx.many("opened",[digest([s,u["workspace"],k,"panel"]) for k,_ in batch])
                from .practice import collect
                outcomes,_=collect(tx,u,{k:r for k,r in batch if k in internal and r["author"]==s},panel=True)
                records = [dict(id=k, practice=outcomes.get(k), warning=wisdom.warning(tx,k,notices), title=r["title"], version=r["version"], state=r["state"],
                                kind=r["kind"], digest=r["digest"], author=r["author"] == s,
                                autoShared=bool(r.get("auto_consent") and r["author"]==s),
                                model=k in cleared, audience=r["audience"],
                                opened=digest([s,u["workspace"],k,"panel"]) in opened,
                                conditions=r.get("conditions",{}),can_revise=bool(r.get("order")),dependencies=[edge["key"] for edge in r["links"]
                                     if edge["type"]=="BASED_ON" and edge["key"] in internal],
                                processing=processing.get(k,{}) if r["author"]==s else {},
                                related=wisdom.soft_links(tx,r,internal,pairs)[:4] if k in internal else [],
                                indicators=counts.get(k),saved=k in bookmarks,
                                family=families[insight.method(r)] if k in internal else None)
                           for k,r in batch]
                return dict(capture=capture.panel_state(tx,u),read_scopes=[k for k in u["audiences"] if audience_ok(u,k)],
                            audiences=[k for k in u["targets"] if audience_ok(u,k)],drafts=drafts,records=records,total=len(filtered),page=page,
                            improvements=wisdom.panels(tx,u,[dict(id=k,**{x:r[x] for x in ("title","version")}) for k,r in filtered],internal),
                            memory=preferences, epoch=u["epoch"],
                            publisher=bool(u.get("publisher")),stale=not fresh)
            if path=="me/board":
                from .credit import board
                return board(tx,u)
            if path == "changes":
                return self.changes(tx,u,a.get("after",0))
            _,previous=self.confirmation(tx,u,parts,a)
            if previous:
                return previous["result"]
            return self.confirmed(tx,u,parts,a,self._write(tx,u,parts,a,source))

    def change_memory(self,token,p,a):
        """One durable intent per member. An ambiguous remote write is never retried."""
        forget=p[1]=="memory"
        with self.db.tx() as tx:
            u=identify(tx,token,"panel")
            s=u["subject"]
            op,previous=self.confirmation(tx,u,p,a)
            if previous:
                return previous["result"]
            check(not tx.get("memory_intent",s),"reconcile")
            items=tx.get("memory",s,{})
            if forget:
                key=p[2]
                check(key in items)
            else:
                d=tx.get("draft",p[2])
                check(d and capture.available(u,d) and d["member"]==s and d["epoch"]==u["epoch"]
                      and d["workspace"]==u["workspace"] and not d.get("done") and
                      d["action"]=="suggest" and d["payload"]["kind"]=="preference"
                      and d["revision"]==a.get("revision"),"conflict")
                text=a.get("text",d["payload"]["text"]).strip()
                check(0<len(text)<=2000)
                key=a.get("replaces")
                check(not key or key in items)
            intent=dict(id=op,epoch=u["epoch"],at=now(),forget=forget,prior=key,
                        value=None if forget else digest(text))
            tx.put("memory_intent",s,intent)
        sent=False
        try:
            retrieval.verify(self,u,())
            if key and not forget:
                check(key in {m["id"] for m in memory_items(None,self.wk,u,receipts=items)})
            with self.db.read() as tx:
                check(identify(tx,token,"panel")==u and tx.get("memory",s,{})==items,"stale")
            sent=True
            if forget:
                self.wk.forget(s,key)
                del items[key]
                result=dict(status="forgotten")
            else:
                saved=self.wk.save(s,text,key)
                check(saved["content"]==text and str(saved["tenant_id"])==str(u["tenant"])
                      and saved["subject_id"] and (not key or saved["id"]==key))
                items[saved["id"]]=dict(digest=digest([saved["subject_id"],text]),approved_until=0)
                result=dict(status="saved",id=saved["id"])
            with self.db.tx() as tx:
                check(identify(tx,token,"panel")==u and tx.get("memory_intent",s)==intent,"stale")
                if not forget:
                    check(d==tx.get("draft",p[2]),"stale")
                    tx.put("draft",p[2],dict(d,done=True,payload={}))
                tx.put("memory",s,items)
                tx.bump("memory/"+s)
                tx.drop("memory_intent",s)
                return self.confirmed(tx,u,p,a,result)
        except Exception:
            if not sent:
                with self.db.tx() as tx:
                    if tx.get("memory_intent",s)==intent:
                        tx.drop("memory_intent",s)
            raise

    def _write(self, tx, u, p, a, drive_source=None):
        s = u["subject"]
        if p==["me","capture","settings"]:
            return capture.change(tx,u,a)
        if len(p)==4 and p[:2]==["me","drafts"] and p[3] in ("dismiss","keep"):
            return capture.manage(tx,u,tx.get("draft",p[2]),p[2],p[3],a)
        if p==["me","derive"]:
            keys=a["sources"]
            check(isinstance(keys,list) and keys and all(isinstance(k,str) for k in keys))
            keys=list(dict.fromkeys(keys))
            live=visible(tx,u,False,keys)
            inputs=[live.get(k) for k in keys]
            check(all(r and r["kind"]=="experience" and r["digest"]==a["sources_digest"].get(r["id"]) for r in inputs),"stale")
            base=inputs[0]
            check(u["targets"].get(base["audience"])==base["kb"] and
                  all((r["kb"],r["audience"])==(base["kb"],base["audience"]) for r in inputs),"scope")
            direction="融合" if len(keys)>1 else "分支"
            key=uid()
            data=dict(title=(base["title"]+" · "+direction)[:180],scenario=base["conditions"].get("scenario",""),
                      evidence_level="proposal")
            tx.put("draft",key,dict(member=s,workspace=u["workspace"],epoch=u["epoch"],action="distill",
                   derivation=direction,payload=data,dependencies=keys,revision=uid(),at=now()))
            return dict(status="private_draft",id=key)
        if p==["me","practice"]:
            if "shared_inputs" in a:
                from .collaboration import verify_sources
                verify_sources(tx,u,a)
            # User-authored draft from the current answer. No transcript upload.
            fields={k:a.get(k,"") for k in ("title",*wisdom.FIELDS,"evidence_level")}
            if not fields["evidence_level"]:
                fields["evidence_level"]="proposal"
            check(all(isinstance(x,str) and len(x)<=4000 for x in fields.values()))
            alias=a.get("alias","")
            key=uid()
            if alias:
                # A writer may have opened the manual editor before the private badge arrived.
                for k,d in tx.items("draft").items():
                    if capture.available(u,d) and d.get("alias")==alias and d.get("auto") and not d.get("kept"):
                        check(not d.get("basis_version") and not d.get("dependencies"),"conflict")
                        tx.put("draft",k,dict(d,done=True,payload={},reason="manual"))
            tx.put("draft",key,dict(member=s,workspace=u["workspace"],epoch=u["epoch"],action="distill",alias=alias,
                payload=fields,dependencies=[],revision=uid(),at=now()))
            return dict(status="private_draft",id=key)
        if len(p)==3 and p[0]=="improvements" and p[2]=="decision":
            item=tx.get("improvement",p[1])
            check(item and item["owner"]==s and item["state"]=="pending" and a["choice"] in ("ignored","explained"))
            tx.put("improvement",p[1],dict(item,state=a["choice"],closed=now()))
            return dict(status=a["choice"])
        if len(p)==4 and p[0]=="me" and (p[1],p[3]) in (("drafts","share"),("suggestions","decision")):
            d = tx.get("draft",p[2])
            check(d and d["member"]==s and d["workspace"]==u["workspace"] and not d.get("done")
                  and d.get("epoch")==u["epoch"])
            check(capture.available(u,d) and d["revision"]==a.get("revision"),"conflict")
            tx.put("draft",p[2],dict(d,done=True,payload={}))
            payload = d["payload"]
            if p[1]=="drafts":
                check(d["action"]=="distill")
                values={**payload,**a.get("edits",{})}
                if d.get("auto"):
                    check(set(values)<={"title","evidence_level",*wisdom.FIELDS} and values.get("evidence_level")!="artifact")
                    for v in values.values():
                        if v:wisdom.allowed_text(v)
                title,text,conditions=wisdom.practice(values)
                deps=a.get("dependencies",d["dependencies"])
                check(set(d["dependencies"])<=set(deps))
                if d.get("derivation"):
                    conditions["evolution"]=d["derivation"]
                previous=d.get("basis_version")
                if previous:
                    base=visible(tx,u,False).get(previous)
                    check(base and base["author"]==s and base["digest"]==a.get("basis_digest") and
                          base["audience"]==a["audience"] and title==base["title"],"stale")
                    check({e["key"] for e in base["links"] if e["type"]=="BASED_ON"}<=set(deps))
                published=enroll_version(tx,u,"experience",title,dict(text=text),a["audience"],previous=previous,
                                         dependencies=deps,conditions=conditions)
                if previous:
                    tx.put("revision_note",published["id"],dict(reason="本人确认补充经验",previous=previous))
                tx.put("draft",p[2],dict(d,done=True,payload={},published=published["id"]))
                return published
            if a["choice"]=="ignore":
                return dict(status="ignored")
            if a["choice"]=="propose":
                check(d["action"]=="assess")
                live=visible(tx,u,False)
                left,right=[live.get(payload[k]) for k in ("target","second")]
                check(left and right and left["kind"]=="experience" and left["audience"]==right["audience"]
                      and left["kb"]==right["kb"])
                detail=wisdom.clean(a["detail"])
                check(detail)
                key=wisdom.signal(tx,left,"comparison",p[2],[left["id"],right["id"]])
                tx.put("improvement",key,dict(tx.get("improvement",key),detail=detail))
                return dict(status="proposed")
            check(d["action"]=="suggest" and a["choice"]=="save")
            text = a.get("text",payload["text"]).strip()
            check(0<len(text)<=2000)
            if payload["kind"]=="project":
                return dict(status="local_project", text=text)
            raise Denied("stale")
        if len(p)==3 and p[0]=="experiences":
            internal=visible(tx,u,False,[p[1]])
            r=internal.get(p[1])
            if not r and p[2]=="revisions":
                r=tx.get("version",p[1])
                check(r and r["state"]=="review" and r.get("order") and r["author"]==s)
            check(r and r["kind"]=="experience" and r["digest"]==a["digest"],"stale")
            if p[2] in ("bookmark","annotation","outcomes","exposure","extension_vote"):
                if a.get("delivery"):
                    check(u["scope"]==scope(tx,u),"stale")
                return insight.respond(tx,u,r,p[2],a,internal,visible(tx,u,True,[p[1]]))
            if p[2]=="feedback":
                if a.get("delivery"):
                    check(u["scope"] and u["scope"]==scope(tx,u),"stale")
                return wisdom.vote(tx,u,r,a,internal,visible(tx,u,True,[p[1]]))
            if p[2]=="revisions":
                check(r["author"]==s and wisdom.clean(a.get("reason",""),400))
                if "edits" in a:
                    title,text,conditions=wisdom.practice(dict(a["edits"],title=r["title"]))
                else:
                    title,text,conditions=r["title"],wisdom.clean(a["text"],20000),{}
                    check(text)
                deps=a.get("dependencies",[e["key"] for e in r["links"] if e["type"]!="REPLACES"])
                if r.get("conditions",{}).get("evolution"):
                    conditions["evolution"]=r["conditions"]["evolution"]
                    for e in r["links"]:
                        if e["type"]!="BASED_ON" or e["key"] in deps:continue
                        prior=tx.get("version",e["key"])
                        check(prior["state"]=="replaced" and any(tx.get("version",dep,{})
                              .get("resource")==prior["resource"] for dep in deps),"stale")
                record=enroll_version(tx,u,"experience",title,dict(text=text),r["audience"],r["id"],deps,
                                      conditions=conditions)
                tx.put("revision_note",record["id"],dict(reason=a["reason"],previous=r["id"]))
                return record
        if len(p)==3 and p[0] in ("policies","documents") and p[2]=="uploads":
            import base64, re
            if drive_source is not None:
                from .drive import publication_source
                version, data = drive_source
                check(not tx.get("restore","hold") and u["scope"] and scope(tx,u)==u["scope"] and
                      publication_source(tx,u,a)==version,"source_changed")
                filename = version["name"]
            else:
                data = base64.b64decode(a["file"], validate=True)
                filename = a["filename"]
            check(u.get("publisher") and 0<len(data)<=8_000_000 and
                  re.fullmatch(r"[\w .-]{1,140}\.(docx|xlsx|pdf|txt|md)",filename,re.I))
            result = enroll_version(tx,u,"policy" if p[0]=="policies" else "document",a["title"],
                                    dict(bytes=data.hex(),filename=filename),a["audience"],
                                    None if p[1]=="new" else p[1], a.get("dependencies",[]),int(a["effective"]))
            if drive_source is not None:
                # Keep private locator out of member-facing knowledge and native index.
                tx.put("drive_origin",result["id"],dict(file=version["file"],version=version["id"],
                       number=version["number"],original=digest(data),principal=version["principal"]))
            return result
        if len(p)==3 and p[0]=="releases":
            r = tx.get("version",p[1])
            check(r and audience_ok(u,r["audience"]) and r["kb"] in u["libraries"] and r["digest"]==a["digest"])
            check(u.get("publisher") or (r["author"]==s and r["kind"]=="experience"))
            if p[2]=="withdraw":
                check(r["state"] not in ("replaced","withdrawn"))
                check(not a.get("unpublished") or r["state"]!="active","stale")
                from .governance import retire_version
                return retire_version(tx,r)
        raise Denied()
