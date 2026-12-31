"""Single-use synthetic collaborative acceptance. No account state or user desktop in reports."""
from pathlib import Path
import os,sys,json,hashlib,time,tempfile,subprocess
from collections import Counter
ROOT=Path(__file__).resolve().parents[1]
entry=Path(sys.argv[0]).resolve()
assert entry in [ROOT/"ops"/tag/"live.py" for tag in ("p091","p092","p095","p095b","p095c","p096","p096b")]
TAG=entry.parent.name
VERSION={"p091":"0.26.0-rc.18","p092":"0.26.0-rc.19","p095":"0.26.0-rc.22","p095b":"0.26.0-rc.23","p095c":"0.26.0-rc.24","p096":"0.26.0-rc.25","p096b":"0.26.0-rc.26"}[TAG]
DIST=ROOT/".lab"/("p096-pack" if TAG=="p096b" else "p095-ready" if TAG=="p095c" else "p095-final" if TAG=="p095b" else TAG+"-it")
sys.path[:0]=[str(DIST/"ops"),str(ROOT/".lab/p070-deps"),str(ROOT/"contracts"),str(ROOT/"contracts"/TAG),
              str(ROOT/"contracts/p090"),str(ROOT/"contracts/p089"),str(ROOT/"ops/p088")]
import runtime
from cases import FACTS,SCENES,PREVIOUS,REMOVED,UNAPPROVED
from observer import identities,Witness
from channels import init,session,provision,populate,log
from flash import Trial,ledger,interact,evidence,check,audit
from assembly import seed,graph_probe,compare_index
from hybrid import exercise
LAB=ROOT/".lab"
OUT=ROOT/"docs/evidence"/("P096/packed" if TAG=="p096b" else "P095/ready" if TAG=="p095c" else "P095/final" if TAG=="p095b" else TAG.upper())
def read(p):return json.loads(p.read_bytes())
def save(k,v):
    f=LAB/(TAG+"-"+k+".json")
    tmp=f.with_suffix(".tmp")
    with tmp.open("w",encoding="utf8",newline="\n") as h:
        json.dump(v,h,ensure_ascii=False,indent=2)
        h.write("\n")
        h.flush()
        os.fsync(h.fileno())
    tmp.replace(f)

def check_scope():
    audit()
    s=read(OUT/"scope.json")
    digest=hashlib.sha256((ROOT/"contracts"/TAG/"cases.py").read_text(encoding="utf8").encode()).hexdigest()
    assert s["material"]==digest and s["fresh_independent_paid"] and s["count"]==len(SCENES)
    assert runtime.ROOT.resolve()==DIST.resolve() and runtime.verify()["release_id"]==VERSION==s["release"]
    assert read(OUT/"wire.json")["entry"] and read(OUT/"wire.json")["negative"]
    for prior in (["p089","p090"]+(["p091","p092"] if TAG.startswith("p095") or TAG.startswith("p096") else ["p091"] if TAG=="p092" else [])):
        assert (LAB/(prior+"-live.lock")).exists()
        assert read(LAB/(prior+"-live.json"))["usage"]==read(ROOT/("docs/evidence/"+prior.upper()+"/flash.json"))["usage"]
    assert read(ROOT/"docs/evidence/P090/accounting.json")["settled"]==124
    assert not any((LAB/f).exists() for f in (TAG+"-live.lock",TAG+"-live.json"))
    assert not list(LAB.glob("meter-"+TAG+"-*")) and not (OUT/"flash.json").exists()
    if TAG=="p095c":
        assert read(OUT.parent/"final"/"accounting.json")["settled"]==103
        assert read(LAB/"p095b-live.json")["closed"] and (LAB/"p095b-live.lock").is_file()
        assert set(read(LAB/"p095b-live.json")["turns"]).isdisjoint(SCENES)
        assert read(OUT/"replay.json")["dispute"]["有效"]==0
        for file,pin in s["scripts"].items():
            assert hashlib.sha256((ROOT/file).read_text(encoding="utf8").encode()).hexdigest()==pin
    if TAG=="p095b":
        assert read(OUT.parent/"accounting.json")["settled"]==3
        assert read(LAB/"p095-live.json")["closed"] and (LAB/"p095-live.lock").is_file()
        assert set(read(LAB/"p095-live.json")["turns"]).isdisjoint(SCENES)
        assert read(OUT/"replay.json")["typed_hr_ambiguity"]
        for file,pin in s["scripts"].items():
            assert hashlib.sha256((ROOT/file).read_text(encoding="utf8").encode()).hexdigest()==pin
    if TAG.startswith("p096"):
        for prior,folder in (("p095","P095"),("p095b","P095/final"),("p095c","P095/ready")):
            history=read(LAB/(prior+"-live.json"))
            assert (LAB/(prior+"-live.lock")).is_file() and history["closed"]
            assert history["usage"]==read(ROOT/"docs/evidence"/folder/"flash.json")["usage"]
        if TAG=="p096b":
            history=read(LAB/"p096-live.json")
            assert (LAB/"p096-live.lock").is_file() and history["closed"] and not history.get("stopped")
            assert history["usage"]==read(OUT.parent/"flash.json")["usage"]
            assert read(OUT.parent/"accounting.json")["unresolved"]==0
            assert set(history["turns"]).isdisjoint(SCENES)
            assert read(OUT/"layout.json")["identical_payload"] and read(OUT/"wire.json")["layout"][0]["full"]
        else:
            assert read(OUT/"diagnosis.json")["recovered"] and read(OUT/"delta.json")["isolation"]
        for file,pin in s["scripts"].items():
            assert hashlib.sha256((ROOT/file).read_text(encoding="utf8").encode()).hexdigest()==pin
    return digest

def scenario(org,worker,ids,cfg,provider,tmp,report,labels):
    cache={}
    for s,prompt in provider.scenes.items():
        step=report["turns"][s]={"trace":[]}
        report["active"]=s
        save("live",report)
        try:
            interact(Witness(org,step,labels,timing=True),provider,cfg,Path(tmp),s,prompt,step)
        except Exception as e:
            code=getattr(e,"code",type(e).__name__)
            signal=step.get("submission",{})
            before=code=="browser_not_ready" and signal.get("phase") in ("address","browser","entry","compose","draft")
            if before:
                step["not_clicked"]=True
            else:
                report["stopped"]=dict(subject=s,reason=code)
        try:
            rows=report["usage"]=ledger(org)
            step.update(evidence(org,s,ids))
            mine=[v for v in rows if v["subject"]==s]
            if not step.get("not_clicked"):
                step["native"]=native=json.loads(subprocess.check_output(
                    ["node",str(ROOT/"contracts/p091/session.mjs"),str(Path(tmp)/s)],stderr=subprocess.DEVNULL,timeout=25))
                anchor=min((n["first"] for n in native["sessions"]),default=None)
                for n in native["sessions"]:
                    n["offset_ms"]=n.pop("first")-anchor
                for e in step["evidence"]:
                    when=e.pop("observed_at_ms")
                    if anchor is not None:e["turn_ms"]=when-anchor
                if not native["sessions"]:report.setdefault("stopped",dict(subject=s,reason="missing_steps"))
            if any(v["status"]!="accounted" or v["connection"]["body_started"]!=1 for v in rows):
                report["stopped"]=dict(subject=s,reason="unsettled_or_repeated")
            if step.get("not_clicked") and mine:
                report["stopped"]=dict(subject=s,reason="unexpected_request")
            if TAG.startswith("p095") or TAG.startswith("p096"):
                with org.db.read() as tx:
                    byid={v:k for k,v in ids.items()}
                    reads=tx.items("source_read")
                    step["consulted"]=sorted(byid.get(reads[t]["version"],"filler")
                      for d in tx.items("delivery").values() if d["member"]==s and d["workspace"]=="desk"
                      for t in d.get("reads",[]))
            exposed=set(step["opened"])
            for evt in step["evidence"]:
                for via in ("main","sidebar","named","field","changes","transfer","route","nearby","concept","contrast"):
                    exposed.update(evt.get(via,[]))
            if exposed & (REMOVED|UNAPPROVED|set(PREVIOUS.values())) or (s=="other" and exposed):
                report["stopped"]=dict(subject=s,reason="visibility")
            if not step.get("not_clicked") and not any(r["reason"] in ("stop","end_turn") and r["call_kind"]=="conversation" for r in mine):
                report.setdefault("stopped",dict(subject=s,reason="no_final"))
        except Exception as e:
            report["stopped"]=dict(subject=s,reason="snapshot_"+type(e).__name__)
        if TAG=="p096" and s=="sim0" and "stopped" not in report:
            from p095.collaboration import share
            try:
                report["member_share"]=share(org,worker,ids,labels,s,("铃","麻布","走廊"))
            except Exception as exc:
                report["stopped"]=dict(subject=s,reason="coordination_"+getattr(exc,"code",type(exc).__name__))
        if TAG.startswith("p095") and "stopped" not in report:
            from p095.collaboration import share,mutate
            try:
                if s=="sim21":
                    report["member_share"]=share(org,worker,ids,labels,"sim21",("枫","印","见面"))
                if s=="sim0":
                    report["member_share"]=share(org,worker,ids,labels)
                if s in ("reader1","sim2","sim3"):
                    report.setdefault("practice",{})[s]=mutate(org,ids,s,cache)
            except Exception as exc:
                report["stopped"]=dict(subject=s,reason="coordination_"+getattr(exc,"code",type(exc).__name__))
                import traceback
                report["location"]=[[Path(f.filename).name,f.lineno] for f in traceback.extract_tb(exc.__traceback__)]
        if "stopped" not in report:report.pop("active",None)
        save("live",report)
        log("observed",s,len(report["usage"]),step.get("through_last_settlement_s"),report.get("stopped",""))
        if report.get("stopped"):break

def main():
    assert sys.argv[1:]==["--fresh-fiction"]
    material=check_scope()
    provider=Trial({s:v[0] for s,v in SCENES.items()})
    provider.meter_prefix=TAG
    ctl=dict(release=runtime.verify()["release_id"],ingest_s=[],categories=Counter())
    report=dict(release=ctl["release"],material=material,turns={},usage=[])
    checks=[]
    with provision(extra_members=45,supervised=True,hybrid=True,index_checks=checks) as (config,b,*_):
        cfg=dict(config,org=provider.org)
        with runtime.services(cfg) as org:
            actors=init(org,b)
            worker=runtime.Worker(org.db,org.wk,org.graph)
            ctl["association"]=graph_probe(org,b,worker)
            if TAG.startswith("p096"):
                def snapshot():
                    result=org.graph.driver.execute_query("MATCH (n:XZVersion) RETURN n.key, n.sequence, n.active, n.digest ORDER BY n.key")
                    with org.db.read() as tx:
                        count=tx.get("epoch","outbox",0)
                        assert count==tx.get("cursor","neo",0)>0
                    return count,[tuple(r) for r in result.records]
                before=snapshot()
                assert before[1] and worker.replay(reset=True) and snapshot()==before
                ctl["staging"]=dict(graph_replay_equal=True,events=before[0],nodes=len(before[1]),
                    database=org.db.engine.dialect.name,graph=org.graph.driver.get_server_info().agent)
            for start in (0,5000):
                ctl["ingest_s"].append(populate(org,worker,actors,start,start+5000,ctl))
            ctl["index"]=compare_index(org,checks[0])
            assert ctl["index"]["matches"] and ctl["index"]["expected"]==10003
            tickets={s:session(org,s,"org","bench","","","") for s in b}
            ctl["tests"]=[]
            for n in (10,50):
                r=exercise(org,tickets,n,"mixed")
                ctl["tests"].append(r)
                save("controls",ctl)
                log("load",n,r["search_p95"],r["task_p95"],r["fits"])
                assert not r["errors"] and r["ok"]==50 and r["requests"]==49
            ids=seed(org,worker,{"old":"sim10","cape":"sim10"} if TAG=="p091" else {"old":"sim20","new":"sim20"} if TAG.startswith("p095") or TAG.startswith("p096") else {})
            ctl["ready"]=compare_index(org,checks[0])
            save("controls",ctl)
            assert ctl["ready"]["matches"] and ctl["ready"]["rrf"]>0 and not ledger(org)
            assert ctl["ready"]["expected"]==10003+len(FACTS)
            labels=identities(org,ids)
            assert len(set(labels.values()))==len(FACTS)
            if TAG in ("p095c","p096","p096b"):
                from p095c.outcomes import prepare
                report["calibration"]=prepare(org,ids)
                assert not ledger(org)
            log("fresh index ready",ctl["ready"]["distinct"])
            with tempfile.TemporaryDirectory(prefix="xz"+TAG[2:]+"-",dir="C:/ProgramData") as folder:
                with (LAB/(TAG+"-live.lock")).open("x",encoding="ascii") as h:h.write(material)
                first=provider.account_sample()
                scenario(org,worker,ids,cfg,provider,folder,report,labels)
                for key,wait in (("immediate",0),("delayed",20)):
                    time.sleep(wait)
                    sample=provider.account_sample()
                    report[key]=str(first-sample) if first is not None and sample is not None else None
                    save("live",report)
    save("controls",dict(ctl,closed=True))
    save("live",dict(report,closed=True))
def start():
    if sys.argv[1:]==["--validate"]:
        print("validated",check_scope(),len(SCENES))
    else:main()
