"""Read native processing receipts and maintain reversible, non-authoritative links."""
from time import monotonic
from . import catalog
from .store import digest, now, check, Denied
from .membership import audience_ok, matching_library
from .governance import activate
from .wisdom import connect, update_signals


def inspect_version(wk,row):
    from .ontology import sections, assertions, inline_terms
    terms,statements,aliases={},{},{}
    def observe(cid,text):
        sections(row,cid,text,terms)
        pairs=list(dict.fromkeys(inline_terms(text)))
        if pairs:
            aliases[cid]=pairs
        edges=list(assertions(text))
        if edges:
            statements[cid]=edges
    facts=wk.inspect(row,observe)
    if facts is not None:
        facts.update(assertions=statements,term_sections=terms,inline_terms=aliases)
    return facts


def stages(data,caps):
    names={"summary":"summary","question":"questions","auto_tag":"auto_tag","wiki":"wiki",
           "graph":"semantic_graph"}
    rows=[]
    def walk(node):
        if isinstance(node,list):
            for child in node:
                walk(child)
        if isinstance(node,dict):
            if "name" in node and "status" in node:
                rows.append(node)
            for k in ("trace","children","spans","stages","root","data","tree","attempts"):
                if k in node:
                    walk(node[k])
    walk(data)
    attempt=max((s.get("attempt") or 0 for s in rows),default=0)
    rows=[s for s in rows if not s.get("attempt") or s["attempt"]==attempt]
    result={}
    for name,cap in names.items():
        entries=[n for n in rows if name in n["name"].lower()]
        state="unknown" if caps.get(cap) else "off"
        count=0
        for row in entries:
            out=row.get("output") or {}
            val=row["status"]
            count+=sum(out.get(k,0) or 0 for k in ("nodes_added","added_tag_count"))
            count+=out.get("questions_generated",out.get("question_count",0)) or 0
            if val in ("failed","error","cancelled"):
                state="failed"
                break
            if out.get("skipped") or val=="skipped":
                state="skipped"
            elif val in ("pending","running","queued","processing"):
                state="pending"
            elif val in ("done","completed","success") and state not in ("pending","skipped"):
                state="done"
        result[cap]=dict(state=state,parts=len(entries),outputs=count)
    return dict(attempt=attempt,steps=result,at=now(),config=digest(caps))


def maintain(store,wk,*,maintenance_seconds=None):
    # Read and query out of the organization transaction. No generated text and no model routing here.
    from . import capture
    with store.tx() as tx:
        from . import practice
        practice.maintain(tx)
        capture.maintain(tx)
        sweep=tx.get("cursor","signal_sweep",0)
        if sweep+86400<now():
            from .insight import refresh_outcomes
            feedback,results={},{}
            for bucket,grouped in (("feedback",feedback),("outcomes",results)):
                for v in tx.items(bucket).values():
                    grouped.setdefault(v["version"],[]).append(v)
            for key,r in tx.many("version",feedback.keys() | results.keys()).items():
                if r["kind"]=="experience" and r["state"]=="active":
                    if key in feedback:
                        update_signals(tx,r,feedback[key])
                    if key in results:
                        refresh_outcomes(tx,r,results[key])
            tx.put("cursor","signal_sweep",now())
    with store.read() as tx:
        rows=catalog.load(tx)[0]
        pending=tx.items("analysis")
        cleanup=tx.items("cleanup")
    libraries={}
    for row in rows.values():
        if row["state"]=="active" and row.get("doc"):
            libraries.setdefault((row["kb"],row["audience"]),{})[row["doc"]]=row
    # Do not hold up new publications behind an entire backfill. Due times and
    # completed items persist. Give unprocessed work priority over a retry.
    started=monotonic()
    candidates=[(k,r) for k,r in rows.items() if r["state"] in ("withdrawn","replaced","active") and r.get("doc")]
    candidates.sort(key=lambda item:(item[1]["state"]=="active",pending.get(item[0],{}).get("next",0)))
    for k,r in candidates:
        if maintenance_seconds is not None and monotonic()-started>=maintenance_seconds:
            break
        caps=wk.capabilities.get(r["kb"],{})
        if r["state"] in ("withdrawn","replaced") and r.get("doc"):
            if cleanup.get(k,{}).get("state") in ("done","retained","reconcile"):
                continue
            state="retained"
            if caps.get("isolated_cleanup"):
                try:
                    wk.remove(r)
                    state="done"
                except Exception:
                    state="reconcile"
            with store.tx() as tx:
                tx.put("cleanup",k,dict(state=state,at=now()))
            continue
        if r["state"]!="active" or not r.get("doc"):
            continue
        prior=pending.get(k,{})
        if prior.get("complete") or prior.get("next",0)>now():
            continue
        others=libraries[(r["kb"],r["audience"])]
        matches=set()
        status=None
        try:
            native=wk.progress(r)
            status=stages(native["stages"],caps)
            status["tags"]=native["tags"]
            if len(others)>1 and not prior.get("searched"):
                condition=r.get("conditions",{})
                query=" ".join(dict.fromkeys(v for v in (r["title"],condition.get("scenario"),condition.get("method"),
                                                        condition.get("applies_to")) if v))
                allowed=[doc for doc in others if doc!=r["doc"]]
                for doc,cid,method in wk.search("@worker",r["kb"],allowed,query,condition.get("scenario") or None):
                    if doc in others and cid in others[doc]["chunks"]:
                        matches.add(doc)
            wait=any(step["state"] in ("pending","unknown") for step in status["steps"].values())
            failed=False
        except Exception:
            wait,failed=True,True
        with store.tx() as tx:
            current=tx.get("version",k)
            if not current or current["state"]!="active" or current["digest"]!=r["digest"]:
                continue
            if status:
                tx.put("processing",k,status)
            for doc in matches:
                other=tx.get("version",others[doc]["id"])
                if other and other["state"]=="active":
                    connect(tx,current,other,"weknora")
            tries=prior.get("tries",0)+1
            tx.put("analysis",k,dict(complete=not wait,tries=tries,searched=not failed,
                   next=now()+min(600,5*2**min(tries,7)),state="unavailable" if failed else "pending" if wait else "done"))


class Worker:
    def __init__(self, store, native, graph):
        self.store, self.native, self.graph = store, native, graph

    def ingest(self, key):
        with self.store.tx() as tx:
            row = tx.get("version", key)
            if not row or row["state"] not in ("queued", "indexing"):
                return
            if not self.authorized(tx, row):
                tx.put("version", key, dict(row, state="review"))
                return
            data = tx.get("staging", key)
            if row["state"] == "queued":
                # A lost reply/crash is ambiguous. Nobody may resubmit until the native result is reconciled.
                tx.put("version", key, dict(row, state="uploading", started=now()))
        if row["state"] == "queued":
            try:
                self.native.verify(dict(self.binding(row), subject=row["author"]))
                if row.get("auto_consent"):
                    self.native.readable(row["author"],row["kb"])
                check(digest(bytes.fromhex(data["bytes"]) if "bytes" in data else data["text"].encode())
                      == row["original"],"stale")
                with self.store.tx() as tx:
                    current=tx.get("version",key)
                    if current["state"]!="uploading":
                        if current["state"]=="withdrawn":
                            tx.put("cleanup",key,dict(state="cancelled",at=now()))
                        return
                    if not self.authorized(tx,current):
                        tx.put("version",key,dict(current,state="review"))
                        return
                doc = self.native.upload(dict(row, **data))
            except Exception:
                with self.store.tx() as tx:
                    value = tx.get("version", key)
                    if value["state"] == "uploading":
                        tx.put("version", key, dict(value, state="reconcile"))
                return
            with self.store.tx() as tx:
                value = tx.get("version", key)
                if value["state"]=="withdrawn":
                    # Capture a late upstream receipt for the normal retention/cleanup path.
                    tx.put("version",key,dict(value,doc=doc))
                    tx.put("cleanup",key,dict(state="pending",at=now()))
                    return
                if value["state"] != "uploading" or not self.authorized(tx, row):
                    tx.put("orphan", key, dict(doc=doc, kb=row["kb"]))
                    return
                row = dict(value, state="indexing", doc=doc)
                tx.put("version", key, row)
        try:
            self.native.verify(dict(self.binding(row),subject=row["author"]))
            if row.get("auto_consent"):
                self.native.readable(row["author"],row["kb"])
            facts = inspect_version(self.native,row)
            if facts is None:
                return
            if row.get("recovered_chunks"):
                check(facts["chunks"]==row["recovered_chunks"],"source_mismatch")
        except Exception:
            with self.store.tx() as tx:
                row = tx.get("version", key)
                if row["state"] == "indexing":
                    n = row.get("attempts", 0)+1
                    tx.put("version", key, dict(row, attempts=n, state="review" if n >= 3 else "indexing"))
            return
        with self.store.tx() as tx:
            row = tx.get("version", key)
            if row["state"] != "indexing":
                return
            if not self.authorized(tx,row):
                tx.put("version",key,dict(row,state="review"))
                return
            row.update(facts, state="ready")
            tx.put("version", key, row)
            if row["kind"] == "experience":
                try:
                    with tx.cx.begin_nested():
                        activate(tx, row)
                        from .capture import preapprove
                        preapprove(tx,row,tx.get("binding",row["author"]))
                except Denied:
                    tx.put("version", key, dict(row, state="review"))

    def binding(self, row):
        with self.store.tx() as tx:
            return tx.get("binding", row["author"])

    @staticmethod
    def authorized(tx, row):
        from .capture import still_consented
        author = tx.get("binding", row["author"])
        from_drive = row["kind"] != "experience" and tx.get("drive_origin",row["id"])
        return (author and author["enabled"] and author["epoch"]==row["author_epoch"] and still_consented(tx,row,author)
                and (not from_drive or author.get("publisher"))
                and ((row["kind"]!="experience" and not from_drive) or matching_library(tx,author,row["audience"],row["kb"]))
                and audience_ok(author,row["audience"]) and author["targets"].get(row["audience"])==row["kb"])

    def replay(self, reset=False):
        with self.store.tx() as tx:
            if reset:
                tx.put("cursor", "neo", 0)
                tx.put("cursor", "retry", 0)
                tx.drop("cursor","resume_at")
        while True:
            with self.store.tx() as tx:
                seq = tx.get("cursor", "neo", 0)+1
                if seq > tx.get("epoch", "outbox", 0):
                    return True
                end=min(seq+99,tx.get("epoch","outbox",0)) if hasattr(self.graph,"project_many") else seq
                keys=[str(i).zfill(16) for i in range(seq,end+1)]
                data=tx.many("outbox",keys)
                batch=[]
                for pos,k in enumerate(keys,seq):
                    change=data.get(k)
                    check(change and change["sequence"]==pos,"missing_event")
                    if change["links"] and batch:
                        break
                    batch.append(change)
                    if change["links"]:
                        break
                if tx.get("cursor","resume_at",0)>now():
                    return False
            try:
                if len(batch)==1:
                    self.graph.project(batch[0])
                else:
                    self.graph.project_many(batch)
            except Exception:
                with self.store.tx() as tx:
                    if tx.get("cursor","neo",0)==seq-1:
                        tx.bump("projection_failures")
                        retries=tx.get("cursor","retry",0)+1
                        tx.put("cursor","retry",retries)
                        if retries>=3:
                            tx.put("cursor","resume_at",now()+min(300,5*2**min(retries-3,6)))
                return False
            with self.store.tx() as tx:
                if tx.get("cursor","neo",0)==seq-1:
                    tx.put("cursor","neo",batch[-1]["sequence"])
                    tx.put("cursor","retry",0)
                    tx.drop("cursor","resume_at")

    def cycle(self,*,maintenance_seconds=None):
        with self.store.read() as tx:
            if tx.get("restore","hold"):
                return False
            items = catalog.load(tx)[0]
        for key, row in items.items():
            if row["state"]=="uploading" and row.get("started",now())+900<now():
                with self.store.tx() as tx:
                    if tx.get("version",key)==row:
                        tx.put("version",key,dict(row,state="reconcile"))
            if row["state"] in ("queued", "indexing"):
                self.ingest(key)
        projected=self.replay()
        maintain(self.store,self.native,maintenance_seconds=maintenance_seconds)
        return projected
