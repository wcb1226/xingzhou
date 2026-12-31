"""P101 one-time synthetic acceptance. No private profiles, prompts from files or live HR data."""
import os,sys,time,hashlib,json,tempfile,traceback,subprocess,secrets
from pathlib import Path
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
ROOT=Path(__file__).resolve().parents[2]
LAB=ROOT/".lab"
OUT=ROOT/"docs/evidence/P101"
APP=LAB/"p101-it/app"
# The synthetic DSH child uses a neutral installation tree. The operator stays local.
if "XZ101_TEMP" in os.environ:
    folder=Path(os.environ.pop("XZ101_TEMP")).resolve()
    assert folder.parent==Path("C:/ProgramData").resolve() and folder.name.startswith("xz101-app-")
    APP=folder/"app"
HERE=ROOT/"contracts/p101"
sys.path[:0]=[str(p) for p in (APP/"ops",LAB/"p101-it/py-deps",HERE,ROOT/"contracts",ROOT/"contracts/p090",
                                ROOT/"contracts/p089",ROOT/"contracts/p088")]
import runtime,control
from organization import practice
from organization.store import uid,now,digest,Denied,check
from env101 import provision
from cases import POLICY,SCENES,FACTS,UNAPPROVED,REMOVED,PREVIOUS
from bench import populate,publish,exercise,log
from assembly import seed,compare_index
from observer import Witness,identities
from dialogue import interact,evidence,ledger

MODEL="deepseek-flash"
ORIGIN="https://api.deepseek.com"
RELEASE="0.26.0-rc.28"
FORBIDDEN=REMOVED|UNAPPROVED|set(PREVIOUS.values())
def read(p):return json.loads(p.read_bytes())
def pin(f):return hashlib.sha256(f.read_bytes()).hexdigest()
def save(key,obj):
    f=LAB/("p101-"+key+".json")
    t=f.with_suffix(".tmp")
    with t.open("w",encoding="utf8",newline="\n") as h:
        json.dump(obj,h,ensure_ascii=False,indent=2)
        h.write("\n")
        h.flush()
        os.fsync(h.fileno())
    t.replace(f)

def scope():
    release=runtime.verify()
    assert __debug__ and release["release_id"]==RELEASE and runtime.ROOT.resolve()==APP.resolve()
    assert release==read(ROOT/"docs/evidence/P101/release.json") and not release["source_dirty"]
    assert len(SCENES)==len({q for q,_ in SCENES.values()})==16
    assert not (LAB/"p101-live.lock").exists() and not (LAB/"p101-live.json").exists()
    assert not list(LAB.glob("meter-p101-*")) and not (OUT/"flash.json").exists()
    files=[HERE/"cases.py",HERE/"bench.py",HERE/"session.mjs",Path(__file__),ROOT/"contracts/isolated_services.py"]
    files+=[ROOT/"contracts"/p for p in ("p088/material.py","p088/dialogue.py","p101/browser.mjs","p101/stack.py","p101/env101.py","p101/policy.py","p101/start.py","p089/assembly.py","p090/observer.py")]
    return dict(release=RELEASE,source=release["source_inventory"],count=len(SCENES),identities=50,
                background=10000,additions=len(FACTS),fixed_once=True,external_model=MODEL,
                authorization="P101 fictional collaboration only; no user spending ceiling",
                scripts={f.relative_to(ROOT).as_posix():pin(f) for f in files})

class Supervisor:
    meter_prefix="p101"
    def __init__(self):
        self.key=os.environ.pop("DEEPSEEK_API_KEY","")
        check(bool(self.key),"no_credential")
        self.org="synthetic-p101-"+secrets.token_hex(16)
        self.bound=set()
        self.ticket=None
    def settings(self,org,cfg):
        name=cfg["subject"]
        check(org.db.org==self.org and name in SCENES and name not in self.bound and
              cfg["domain"]=="org" and cfg["workspace"]=="desk" and cfg["mode"]=="synthetic-only")
        check(not Path(cfg["space"]).exists() and (LAB/"p101-live.lock").is_file())
        self.bound.add(name)
        mode=runtime.policy("http://127.0.0.1:1")
        # RC.28 requires numeric limits. No extra campaign cap below machine range.
        cap=dict(requests=sys.maxsize,amount=sys.maxsize,parallel=4)
        return dict(mode,simulation=False,origin=ORIGIN,it_hosts=["api.deepseek.com"],credential=self.key,
                    external_requests=None,pricing=dict(input=100,cache=2,output=400,version="P101-weekend-e8"),
                    all=cap,member=cap)
    def attach(self,org,ticket,cfg):
        with org.db.read() as tx:
            check(tx.org==self.org and len(tx.items("binding"))==50 and
                  all(v["issuer"]=="synthetic" and v["model"]==MODEL for v in tx.items("binding").values()))
            check(all(v["status"]=="accounted" for v in tx.items("usage").values()),"pending")
        check(cfg["origin"]==ORIGIN and cfg["model"]==MODEL and not cfg["simulation"])
        self.ticket=ticket

class Observed(Witness):
    """Only the operator supplies a short-lived, exact-byte clearance. The shipped gateway consumes it unchanged."""
    def __init__(self,org,step,labels,supervisor,name):
        super().__init__(org,step,labels,timing=True)
        self.who=name
        self.supervisor=supervisor
        self.stats=step["authorization"]=dict(issued=0,rejected=0)
    def begin_request(self,token,path,label,body,raw,simulation,reserve):
        def issue(tx,u,purpose):
            t=self.supervisor.ticket
            if not (t and not simulation and tx.org==self.supervisor.org and token==t["model"] and
                    path=="/anthropic/v1/messages" and u["issuer"]=="synthetic" and
                    u["model"]==body.get("model")==MODEL and u["subject"]==self.who==t["subject"] and
                    u["workspace"]==t["workspace"]=="desk" and u["domain"]=="org" and
                    u["scope"]==t["scopeStamp"] and u["epoch"]==t["epoch"] and
                    purpose in ("conversation","session-title","compaction","auxiliary","unclassified") and
                    SCENES[self.who][0] in json.dumps(body.get("messages",[]),ensure_ascii=False)):
                self.stats["rejected"]+=1
                raise Denied("operator_scope")
            rule={k:u[k] for k in ("epoch","subject","workspace","scope","domain","model")}
            handle=digest(raw)
            tx.put("clearance",handle,dict(rule,expires=now()+30,target=ORIGIN,purpose=purpose))
            ticket=reserve(tx,u,purpose)
            tx.drop("clearance",handle)
            self.stats["issued"]+=1
            return ticket
        return self.inner.begin_request(token,path,label,body,raw,simulation,issue)

def member_share(org,worker,ids,labels):
    t=control.session(org,"sim0","org","desk","","","")
    with org.db.read() as tx:
        drafts=[(k,d) for k,d in tx.items("draft").items() if d["member"]=="sim0" and
                d["action"]=="distill" and not d.get("done") and not d["dependencies"]]
    if len(drafts)!=1:return "no_unique_draft"
    k,d=drafts[0]
    if not all(w in json.dumps(d["payload"],ensure_ascii=False) for w in ("绳","麻","盒")):return "not_confirmed"
    shared=org.host(t["panel"],"me/drafts/"+k+"/share",dict(revision=d["revision"],confirm=True,request=uid(),audience="studio"))
    with ThreadPoolExecutor(max_workers=1) as pool:publish(org,worker,[shared["id"]],pool)
    ids["member"]=shared["id"]
    labels.update(identities(org,{"member":shared["id"]}))
    return "confirmed_and_indexed"

def feedback(org,ids):
    key=ids["meter"]
    control.practice_clearance(org,key,MODEL,now()+3600,"P101 synthetic aggregate consent")
    with org.db.read() as tx:
        row=tx.get("version",key)
    # Three simulated colleagues enter results through the normal actions. No blind question used here.
    for n,(episode,value) in enumerate([("A"*16,"effective"),("A"*16,"effective"),("B"*16,"problem")]):
        t=control.session(org,"sim"+str(37+n),"org","bench","","","")
        data=org.invoke(t["mcp"],"search",dict(query=row["title"],entity=row["title"]))
        ref=next(x["ref"] for x in data["items"]+data.get("named_titles",[]) if x["title"]==row["title"])
        citation=org.invoke(t["mcp"],"open",dict(ref=ref))["citation"][1:-1]
        alias=digest(uid())
        org.observe(t["observer"],dict(alias=alias,turn=digest(uid()),reads=[citation],citations=[citation]))
        common=dict(confirm=True,receipt=citation,delivery=alias,digest=row["digest"],share_result=True)
        prefix="experiences/"+key+"/"
        if n==2:org.host(t["panel"],prefix+"feedback",dict(common,value="helpful",request=uid()))
        org.host(t["panel"],prefix+"outcomes",dict(common,value=value,scene="same",variant="same",
            episode=episode,occurred="2026-12-24",request=uid(),place="local",channel="onsite"))
    with org.db.tx() as tx:practice.maintain(tx)
    return dict(reports=3,episodes=2,effective=1,problem=1,helpful=1)
def collect(org,ids,who,folder,step):
    step.update(evidence(org,who,ids))
    if (folder/who).exists():
        data=subprocess.check_output(["node",str(HERE/"session.mjs"),str(folder/who)],stderr=subprocess.DEVNULL,
                       timeout=25,creationflags=subprocess.CREATE_NO_WINDOW)
        step["native"]=native=json.loads(data)
        check(not native["keysInTools"] and not native["pathsInTools"],"tool_content_review")
        start=min((v["first"] for v in native["sessions"]),default=None)
        for item in native["sessions"]:item["offset_ms"]=item.pop("first")-start
        for evt in step["evidence"]:
            when=evt.pop("observed_at_ms")
            if start is not None:evt["relative_ms"]=when-start
    visited=set(step["opened"]+step["linked"])
    for ev in step["evidence"]:
        for k in ("main","concept","sidebar","field","named","contrast","transfer","route","nearby","changes"):
            visited.update(ev.get(k,[]))
    check(not visited.intersection(FORBIDDEN) and (not visited or who!="other"),"visibility")

def campaign(org,provider,cfg,worker,ids,checks,report):
    labels=identities(org,ids)
    assert len(set(labels.values()))==len(FACTS)
    with tempfile.TemporaryDirectory(prefix="xz101-",dir="C:/ProgramData") as tmp:
        folder=Path(tmp)
        with (LAB/"p101-live.lock").open("x",encoding="ascii") as f:f.write(pin(OUT/"scope.json"))
        for name,(prompt,_) in SCENES.items():
            if name=="sim10":
                from policy import publish_policy
                ids["policy"]=publish_policy(org,worker,control,POLICY)
                labels.update(identities(org,{"policy":ids["policy"]}))
                report["after_policy"]=compare_index(org,checks[0])
                check(report["after_policy"]["matches"],"policy_index")
            step=report["turns"][name]={"trace":[]}
            report["active"]=name
            save("live",report)
            try:
                view=Observed(org,step,labels,provider,name)
                interact(view,provider,cfg,folder,name,prompt,step)
                provider.ticket=None
                collect(org,ids,name,folder,step)
                mine=[r for r in ledger(org) if r["subject"]==name]
                check(all(r["status"]=="accounted" for r in mine) and len(mine)==view.stats["issued"],"ledger")
                check(not view.stats["rejected"] and any(r["reason"] in ("stop","end_turn") and
                      r["call_kind"]=="conversation" for r in mine),"no_final")
                if name=="sim0":
                    report["share"]=member_share(org,worker,ids,labels)
                    report["after_share"]=compare_index(org,checks[0])
                    check(report["after_share"]["matches"],"index")
                if name=="reader2":report["feedback"]=feedback(org,ids)
                report.pop("active")
            except Exception as exc:
                report["stopped"]=failure(exc)
            finally:
                provider.ticket=None
                report["usage"]=rows(org)
                save("live",report)
            log("first submission",name,len(report["usage"]),step.get("through_last_settlement_s"),report.get("stopped",""))
            if report.get("stopped"):break

def failure(exc):
    return dict(kind=getattr(exc,"code",type(exc).__name__),
                locations=[[Path(f.filename).name,f.lineno] for f in traceback.extract_tb(exc.__traceback__)[-5:]])

def rows(org):
    with org.db.read() as tx:
        return [{k:v.get(k) for k in ("subject","call_kind","status","reason","first_ms","phase",
                "upstream_status","fault","input","output","cache","cache_created","amount","tariff","at","finished","connection")}
                |dict(receipt=digest(key)[:20]) for key,v in sorted(tx.items("usage").items(),key=lambda pair:pair[1]["at"])]

def graph_check(org,worker):
    def snapshot():
        result=org.graph.driver.execute_query("MATCH (n:XZVersion) RETURN n.key, n.sequence, n.active, n.digest ORDER BY n.key")
        with org.db.read() as tx:
            count=tx.get("epoch","outbox",0)
            assert count==tx.get("cursor","neo",0)>0
        return count,[tuple(r) for r in result.records]
    start=time.monotonic()
    before=snapshot()
    assert before[1] and worker.replay(reset=True) and snapshot()==before
    return dict(events=before[0],nodes=len(before[1]),idempotent=True,seconds=round(time.monotonic()-start,2))

def main():
    assert __debug__ and sys.argv[1:] in (["--freeze"],["--fiction-once"])
    config=scope()
    if sys.argv[1]=="--freeze":
        with (OUT/"scope.json").open("x",encoding="utf8",newline="\n") as file:
            file.write(json.dumps(config,indent=2)+"\n")
        log("frozen",config["release"],len(FACTS),len(SCENES))
        return
    assert config==read(OUT/"scope.json")
    assert APP.parent.name.startswith("xz101-app-")
    provider=Supervisor()
    ctl=dict(release=RELEASE,categories=Counter())
    report=dict(release=RELEASE,scope=pin(OUT/"scope.json"),turns={},usage=[])
    checks=[]
    with provision(extra_members=45,supervised=True,hybrid=True,index_checks=checks) as (c,b,*_):
        cfg=dict(c,org=provider.org)
        runtime.managed(dict(cfg,action="provision_graph"))
        with runtime.services(cfg) as org:
            for s,v in b.items():
                v["workspaces"]=["desk","bench"]
                if s!="other":v["targets"]={"studio":v["libraries"][0]}
                control.bind(org,s,v)
            with org.db.read() as tx:
                actors=[dict(tx.get("binding","sim"+str(i)),subject="sim"+str(i)) for i in range(45)]
            worker=runtime.Worker(org.db,org.wk,org.graph)
            ctl.update(identities=len(b),database=org.db.engine.dialect.name,graph=org.graph.driver.get_server_info().agent)
            try:
                ctl["ingest_s"]=populate(org,worker,actors,0,10000,ctl)
            except Exception:
                snap=checks[0]()
                snap.pop("pairs",None)
                with org.db.read() as tx:
                    states=Counter((r["state"]+"_"+str(r.get("attempts",0))) for r in tx.items("version").values())
                log("pre-submission diagnostic",snap,states)
                save("setup-"+str(time.time_ns()),dict(index=snap,states=states))
                raise
            ctl["index"]=compare_index(org,checks[0])
            assert ctl["index"]["matches"] and ctl["index"]["expected"]==10000
            save("controls",ctl)
            tickets={s:control.session(org,s,"org","bench","","","") for s in b}
            ctl["load"]=[]
            for n in (10,50):
                item=exercise(org,tickets,n,"mixed")
                ctl["load"].append(item)
                log("synthetic service pressure",n,item["search_p95"],item["task_p95"],item["ok"])
                save("controls",ctl)
                check(item["ok"]==50 and not item["errors"],"load")
            ids=seed(org,worker,{"v1":"sim30","v2":"sim30"})
            ctl["ready"]=compare_index(org,checks[0])
            save("controls",ctl)
            assert ctl["ready"]["matches"] and ctl["ready"]["rrf"]>0 and not ledger(org)
            assert ctl["ready"]["expected"]==10000+len(FACTS)
            log("independent index ready",ctl["ready"]["distinct"])
            campaign(org,provider,cfg,worker,ids,checks,report)
            report["usage"]=rows(org)
            save("live",report)
            if not report.get("stopped"):
                ctl["projection"]=graph_check(org,worker)
                save("controls",ctl)
    save("controls",dict(ctl,closed=True))
    save("live",dict(report,closed=True))

if __name__=="__main__":
    try:main()
    except Exception as e:
        log("operator stopped",failure(e))
        sys.exit(1)
