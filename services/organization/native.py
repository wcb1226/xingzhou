"""Native WeKnora 0.9 API adapters. Authentication material stays on the service host."""
import re
import json
import httpx
from neo4j import GraphDatabase
from .store import check, digest, Denied


def safe(item):
    check(isinstance(item, str) and re.fullmatch("[a-zA-Z0-9_-]{1,160}", item), "unavailable")
    return item


class WeKnora:
    def __init__(self, base, credentials, transport=None):
        check(base.startswith(("https://", "http://127.0.0.1:")))
        self.credentials = credentials
        self.capabilities = {}
        self.http = httpx.Client(base_url=base.rstrip("/")+"/api/v1/", timeout=8, limits=httpx.Limits(max_keepalive_connections=48,max_connections=64), follow_redirects=False,
                                 trust_env=False, transport=transport)

    def api(self, subject, path, body=None, method=None, *, envelope=False, **kwargs):
        token = self.credentials(subject)
        check(token)
        verb=method or ("POST" if body is not None else "GET")
        for attempt in range(2):
            try:
                answer=self.http.request(verb,path,headers={"Authorization":"Bearer "+token},json=body,**kwargs)
                break
            except (httpx.ReadError,httpx.RemoteProtocolError):
                # A broken idle connection may be replaced for a read only. Never retry paid or mutating operations.
                if attempt or verb!="GET":
                    raise
        if answer.status_code in (401,403):
            exc=Denied()
            exc.stage="native_http_"+str(answer.status_code)
            raise exc
        check(answer.is_success, "unavailable")
        if answer.status_code == 204:
            return None
        result = answer.json()
        check(result.get("success", True), "unavailable")
        return result if envelope else result.get("data", result)

    def pages(self,s,path,parameters):
        # Keep the native page size, not an arbitrary cap on the total number of results.
        seen=set()
        total=None
        while True:
            result=self.api(s,path,params=parameters(len(seen)),envelope=True)
            rows=result.get("data") or []
            count=result.get("total")
            if count is not None:
                check(type(count) is int and count>=0 and (total is None or total==count),"stale")
                total=count
            check(isinstance(rows,list) and len(rows)<=50,"unavailable")
            for item in rows:
                check(item["id"] not in seen,"stale")
                seen.add(item["id"])
                yield item
            if total is None or len(seen)==total:
                check(total is not None or len(rows)<50,"unavailable")
                return
            check(len(rows)==50 and len(seen)<total,"stale")

    def verify(self, member):
        s = member["subject"]
        me = self.api(s, "auth/me")
        check(str(me["user"]["id"]) == str(member["wk"]) and str(me["tenant"]["id"]) == str(member["tenant"]))
        groups = self.api(s, "organizations")
        if isinstance(groups, dict):
            groups = groups.get("organizations") or groups.get("list") or []
        check(any(str(g["id"]) == member["wk_org"] for g in groups))

    def readable(self, subject, kb):
        found = self.api(subject, "knowledge-bases/"+safe(kb))
        check(found["id"] == kb)

    def memory(self, s, wanted):
        settings = self.api(s, "memory/settings")
        if not settings.get("effective") or settings.get("write_mode") != "explicit_only":
            return {}
        pending=set(wanted)
        found={}
        for r in self.pages(s,"memory/items",lambda offset:dict(status="active",limit=50,offset=offset)):
            if r["id"] in pending:
                pending.remove(r["id"])
                if (r.get("status")=="active" and r.get("kind")=="preference"
                        and r.get("origin")=="manual" and not r.get("invalid_at")):
                    found[r["id"]]=r
                if not pending:
                    break
        return found

    def save(self, s, text, replace=None):
        if replace:
            return self.api(s, "memory/items/"+safe(replace), dict(content=text, importance=3), "PUT")
        return self.api(s, "memory/items", dict(content=text, kind="preference", importance=3))

    def forget(self, s, item):
        self.api(s, "memory/items/"+safe(item), method="DELETE")

    def upload(self, row):
        prefix = "knowledge-bases/"+safe(row["kb"])+"/knowledge"
        if row["kind"] == "experience":
            rec = self.api("@worker", prefix+"/manual", dict(title=row["title"], content=row["text"], status="publish"))
        else:
            rec = self.api("@worker", prefix+"/file", method="POST",
                           files={"file": (row["filename"], bytes.fromhex(row["bytes"]))})
        return safe(rec["id"])

    def chunk(self, s, kb, doc, key):
        c = self.api(s, "chunks/by-id/"+safe(key))
        check(c["knowledge_id"] == doc and c["knowledge_base_id"] == kb and c["id"] == key
              and c["content"].strip() and c.get("content_revision") is not None, "stale")
        return c

    def inspect(self, row, on_chunk=None):
        doc = safe(row["doc"])
        item = self.api("@worker", "knowledge/"+doc)
        check(item["knowledge_base_id"] == row["kb"] and item["id"] == doc, "stale")
        check(item["parse_status"] != "failed", "failed")
        if item["parse_status"] != "completed":
            return None
        if row["kind"] != "experience":
            # Worker-only original. Never forward a download link or contributor credentials to a viewer.
            original = self.http.get("knowledge/"+doc+"/download",
                                     headers={"Authorization":"Bearer "+self.credentials("@worker")})
            check(original.status_code==200 and digest(original.content)==row["original"],"stale")
        stages = self.api("@worker", "knowledge/"+doc+"/stages")
        chunks = {}
        for part in self.pages("@worker","chunks/"+doc,lambda offset:dict(page=offset//50+1,page_size=50)):
            c = self.chunk("@worker", row["kb"], doc, part["id"])
            if on_chunk:
                on_chunk(c["id"],c["content"])
            chunks[c["id"]] = [c["content_revision"], digest(c["content"])]
        check(chunks, "unavailable")
        return dict(chunks=chunks, order=list(chunks), stages_digest=digest(stages))

    def progress(self,row):
        base="knowledge/"+safe(row["doc"])
        info=self.api("@worker",base)
        check(info["id"]==row["doc"] and info["knowledge_base_id"]==row["kb"],"stale")
        result=dict(stages=self.api("@worker",base+"/stages"))
        result["tags"]=[t["name"] for t in info.get("tags") or [] if t.get("name") and
                        t.get("knowledge_base_id",row["kb"])==row["kb"]]
        return result

    def remove(self,row):
        doc="knowledge/"+safe(row["doc"])
        info=self.api("@worker",doc)
        check(info["id"]==row["doc"] and info["knowledge_base_id"]==row["kb"],"stale")
        self.api("@worker",doc,method="DELETE")

    def search(self,s,kb,docs,query,entity=""):
        for _,doc,cid,how in self.discover(s,{kb:docs},query,entity):
            yield doc,cid,how

    @staticmethod
    def _filtered_batches(ids,req):
        # WeKnora v0.9.3 HybridSearch accepts 1 MiB JSON. Keep every predicate.
        # A separate bound leaves room for other SQLite parameters on large requests.
        # Document ids are validated on upload. For plain ASCII ids put an exact
        # bound on their JSON array without serializing the entire predicate twice.
        overhead=len(json.dumps(dict(req,knowledge_ids=[]),separators=(",",":"),ensure_ascii=False).encode())
        pending=[ids]
        while pending:
            part=pending.pop()
            data=dict(req,knowledge_ids=part)
            plain="".join(part)
            size=(overhead+len(plain)+3*len(part)-1 if re.fullmatch("[A-Za-z0-9_-]+",plain)
                  else len(json.dumps(data,separators=(",",":"),ensure_ascii=False).encode()))
            if len(part)<=16000 and size<=1048576:
                yield data
            else:
                check(len(part)>1,"query_size")
                mid=len(part)//2
                pending.extend((part[mid:],part[:mid]))

    def discover(self,s,libraries,query,entity="",count=20):
        """Group only explicitly compatible libraries. Never drop the document predicate."""
        # WeKnora v0.9.3 normalizedMatchCount caps its retrieval pool at 500.
        check(query.strip() and type(count) is int and count>0)
        count=min(count,500)
        groups={}
        for kb,docs in libraries.items():
            if not docs:
                continue
            self.readable(s,kb)
            caps=self.capabilities.get(kb,{})
            group=(caps.get("search_group") or "single/"+kb,caps.get("vector",True),
                   caps.get("keywords",True),caps.get("rerank_model"))
            groups.setdefault(group,[]).append(kb)
        ranked=[]
        for (_,vector,keywords,rerank),kbs in groups.items():
            for start in range(0,len(kbs),12):
                keys=kbs[start:start+12]
                ids=[doc for k in keys for doc in libraries[k]]
                check(len(set(ids))==len(ids),"ambiguous_document")
                base=dict(query_text=query,match_count=count,skip_context_enrichment=True,
                          disable_vector_match=not vector,disable_keywords_match=not keywords)
                if len(keys)>1:
                    base["knowledge_base_ids"]=keys
                if rerank:
                    base["rerank"]=dict(enabled=True,model_id=rerank,top_k=count)
                for req in self._filtered_batches(ids,base):
                    batch=req["knowledge_ids"]
                    try:
                        hits=self.api(s,"knowledge-bases/"+safe(keys[0])+"/hybrid-search",req) or []
                    except (Denied,httpx.TransportError) as exc:
                        if isinstance(exc,Denied) and exc.code!="unavailable":
                            raise
                        # Preserve successful authorized libraries. No fallback on permission errors.
                        yield keys[0],"","","unavailable"
                        continue
                    sent=set(batch)
                    ranked.append([(hit["knowledge_base_id"],hit["knowledge_id"],hit["id"],"hybrid")
                                   for hit in hits if hit.get("knowledge_base_id") in keys and
                                   hit.get("knowledge_id") in sent and hit["knowledge_id"] in libraries[hit["knowledge_base_id"]]])
        # Compare ranks rather than raw distances from different embedding spaces.
        from itertools import zip_longest
        for level in zip_longest(*ranked):
            yield from (hit for hit in level if hit is not None)
        for kb,docs in libraries.items():
            for doc,cid,how in self.graph_hits(s,kb,docs,query,entity):
                yield kb,doc,cid,how

    def graph_hits(self,s,kb,docs,query,entity):
        base="knowledge-bases/"+safe(kb)
        caps=self.capabilities.get(kb,{})
        if entity is None or not caps.get("semantic_graph",False):
            return
        # Only emit validated evidence pointers. Never return graph summaries or hidden counts.
        try:
            word=entity.strip() or query.strip()
            if len(word)>512:
                yield None,None,"unavailable"
                return
            graph = self.api(s, base+"/graph-search", {"query":word})
            check(graph["knowledge_base_id"] == kb)
            for entity in graph.get("entities") or []:
                if entity["knowledge_id"] in docs:
                    for cid in entity["source_chunk_ids"]:
                        yield entity["knowledge_id"], cid, "graph"
        except (httpx.HTTPError, Denied) as exc:
            if isinstance(exc, Denied) and exc.code == "forbidden":
                raise
            yield None, None, "unavailable"


class Neo:
    def __init__(self, uri, auth):
        self.driver = GraphDatabase.driver(uri, auth=auth, max_transaction_retry_time=3, connection_timeout=4)

    def provision(self):
        """Run under deployment credentials only, never on interactive connections."""
        self.driver.execute_query("CREATE CONSTRAINT xz_key IF NOT EXISTS FOR (n:XZVersion) REQUIRE n.key IS UNIQUE")

        self.driver.execute_query("CREATE INDEX xz_topic IF NOT EXISTS FOR (n:XZVersion) ON (n.topic)")
        self.driver.execute_query("CREATE INDEX xz_method IF NOT EXISTS FOR (n:XZVersion) ON (n.method)")

        self.driver.execute_query("CREATE INDEX xz_technique IF NOT EXISTS FOR (n:XZVersion) ON (n.technique)")

    def project_many(self,events):
        # Only independent versions. Events for any one version are strictly ordered
        # by the caller. An interrupted commit can be replayed with the same sequence.
        check(events and all(not e["links"] for e in events))
        self.driver.execute_query("""UNWIND $events AS e
            WITH e ORDER BY e.sequence
            MERGE (n:XZVersion {key:e.key})
            WITH n,e WHERE coalesce(n.sequence,0) <= e.sequence
            SET n.sequence=e.sequence,n.event=e.event,n.digest=e.digest,n.active=e.active,
                n.objects=CASE WHEN e.active THEN e.objects ELSE null END,
                n.topic=CASE WHEN e.active THEN e.topic ELSE null END,
                n.method=CASE WHEN e.active THEN e.method ELSE null END,
                n.technique=CASE WHEN e.active THEN e.technique ELSE null END,
                n.scene=CASE WHEN e.active THEN e.scene ELSE null END""",events=events)

    def project(self, event):
        def write(tx):
            result = tx.run("""MERGE (n:XZVersion {key:$key})
                WITH n WHERE coalesce(n.sequence,0) <= $sequence
                SET n.sequence=$sequence,n.event=$event,n.digest=$digest,n.active=$active,
                    n.objects=CASE WHEN $active THEN $objects_list ELSE null END,
                    n.topic=CASE WHEN $active THEN $activity ELSE null END,
                    n.method=CASE WHEN $active THEN $family ELSE null END,
                    n.technique=CASE WHEN $active THEN $action_hash ELSE null END,
                    n.scene=CASE WHEN $active THEN $scene_hash ELSE null END RETURN n.key""",
                    action_hash=event.get("technique"),scene_hash=event.get("scene"),
                    family=event.get("method"),objects_list=event.get("objects"),activity=event.get("topic"),**event)
            if not result.single():
                return
            for link in event["links"]:
                check(link["type"] in ("REPLACES", "BASED_ON", "USES", "IMPLEMENTS"))
                tx.run("MATCH (n:XZVersion {key:$key}) MERGE (p:XZVersion {key:$target}) "
                       "MERGE (n)-[:"+link["type"]+"]->(p)", key=event["key"], target=link["key"]).consume()
        with self.driver.session() as session:
            session.execute_write(write)

    def contrasts(self,key,allowed,page,size):
        records=self.driver.execute_query("""MATCH (v:XZVersion {key:$key})
            WHERE v.active AND (v.topic IS NOT NULL OR v.objects IS NOT NULL)
            MATCH (w:XZVersion) WHERE w.active
            AND (w.topic=v.topic OR (v.objects IS NOT NULL AND w.objects IS NOT NULL
                AND any(o IN v.objects WHERE o IN w.objects)))
            AND w.key<>v.key AND w.key IN $allowed
            RETURN w.key AS id,w.digest AS revision ORDER BY id SKIP $skip LIMIT $take""",
            key=key,allowed=list(allowed),skip=(page-1)*size,take=size+1).records
        return [(r["id"],r["revision"]) for r in records]

    def alternatives(self,key,allowed):
        result=self.driver.execute_query("""MATCH (s:XZVersion {key:$key})
            WHERE s.active AND s.method IS NOT NULL
            MATCH (other:XZVersion {method:s.method})
            WHERE other.active AND other.key<>s.key AND other.key IN $allowed
            RETURN other.key AS id,other.digest AS digest ORDER BY other.sequence DESC""",
            key=key,allowed=list(allowed))
        return [r["id"] for r in result.records if r["id"] in allowed and allowed[r["id"]]["digest"]==r["digest"]]

    def transfers(self,key,allowed):
        # A shared action across different scenarios is a lead, never a dependency.
        # Apply the grant set before grouping so inaccessible examples cannot crowd it out.
        result=self.driver.execute_query("""MATCH (s:XZVersion {key:$key})
            WHERE s.active AND s.technique IS NOT NULL AND s.digest=$digest
            MATCH (other:XZVersion {technique:s.technique})
            WHERE other.active AND other.scene<>s.scene AND other.key IN $allowed
            WITH other ORDER BY other.sequence DESC, other.key
            WITH other.scene AS topic,head(collect(other)) AS representative
            RETURN representative.key AS id,representative.digest AS digest
            ORDER BY representative.sequence DESC, representative.key""",
            key=key,digest=allowed[key]["digest"],allowed=list(allowed))
        return [r["id"] for r in result.records if r["id"] in allowed and allowed[r["id"]]["digest"]==r["digest"]]

    def paths(self, key, allowed):
        return [path["chain"] for path in self.routes(key,allowed)]

    def routes(self, key, allowed, *, page=None):
        # A release comparison needs all paths. For interactive browsing look one ahead.
        tail="" if page is None else " SKIP $skip LIMIT 25"
        args={} if page is None else {"skip":24*(page-1)}
        result = self.driver.execute_query("""MATCH p=(s:XZVersion {key:$key})-[:BASED_ON|USES|IMPLEMENTS*1..3]-(m:XZVersion)
            WHERE all(n IN nodes(p) WHERE n.active AND n.key IN $allowed)
            RETURN [n IN nodes(p) | [n.key,n.digest]] AS chain,
            [e IN relationships(p) | [type(e),startNode(e).key,endNode(e).key]] AS edges ORDER BY chain,edges"""+tail, key=key, allowed=list(allowed),**args)
        return [dict(chain=r["chain"],edges=r["edges"]) for r in result.records]
