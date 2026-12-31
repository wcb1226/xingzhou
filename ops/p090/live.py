"""Single-use synthetic collaborative acceptance. No account state or user desktop in reports."""
from pathlib import Path
import os,sys,json,hashlib,time,tempfile
from collections import Counter
ROOT=Path(__file__).resolve().parents[2]
DIST=ROOT/".lab/p090-dist"
sys.path[:0]=[str(DIST/"ops"),str(ROOT/".lab/p070-deps"),str(ROOT/"contracts"),str(ROOT/"contracts/p090"),
              str(ROOT/"contracts/p089"),str(ROOT/"ops/p088")]
import runtime
from cases import FACTS,SCENES,PREVIOUS,REMOVED,UNAPPROVED
from observer import identities,Witness
from channels import init,session,provision,populate,log
from flash import Trial,ledger,interact,evidence,check,audit
from assembly import seed,graph_probe,compare_index
from hybrid import exercise
LAB=ROOT/".lab"
OUT=ROOT/"docs/evidence/P090"
def read(p):return json.loads(p.read_bytes())
def save(k,v):
    f=LAB/("p090-"+k+".json")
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
    digest=hashlib.sha256((ROOT/"contracts/p090/cases.py").read_text(encoding="utf8").encode()).hexdigest()
    assert s["material"]==digest and s["fresh_independent_paid"] and s["count"]==len(SCENES)
    assert runtime.ROOT.resolve()==DIST.resolve() and runtime.verify()["release_id"]=="0.26.0-rc.15"
    assert read(OUT/"pool.json")["closed"] and read(OUT/"surface.json")["entry"]
    assert read(LAB/"p089-live.json")["usage"]==read(ROOT/"docs/evidence/P089/flash.json")["usage"]
    assert not any((LAB/f).exists() for f in ("p090-live.lock","p090-live.json"))
    assert not list(LAB.glob("meter-p090-*")) and not (OUT/"flash.json").exists()
    return digest

def scenario(org,worker,ids,cfg,provider,tmp,report,labels):
    for s,prompt in provider.scenes.items():
        step=report["turns"][s]={"trace":[]}
        report["active"]=s
        save("live",report)
        try:
            interact(Witness(org,step,labels),provider,cfg,Path(tmp),s,prompt,step)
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
            if any(v["status"]!="accounted" or v["connection"]["body_started"]!=1 for v in rows):
                report["stopped"]=dict(subject=s,reason="unsettled_or_repeated")
            if step.get("not_clicked") and mine:
                report["stopped"]=dict(subject=s,reason="unexpected_request")
            exposed=set(step["opened"])
            for evt in step["evidence"]:
                for via in ("main","sidebar","changes","transfer","route","nearby"):
                    exposed.update(evt.get(via,[]))
            if exposed & (REMOVED|UNAPPROVED|set(PREVIOUS.values())) or (s=="other" and exposed):
                report["stopped"]=dict(subject=s,reason="visibility")
            if not step.get("not_clicked") and not any(r["reason"] in ("stop","end_turn") and r["call_kind"]=="conversation" for r in mine):
                report.setdefault("stopped",dict(subject=s,reason="no_final"))
        except Exception as e:
            report["stopped"]=dict(subject=s,reason="snapshot_"+type(e).__name__)
        if "stopped" not in report:report.pop("active",None)
        save("live",report)
        log("observed",s,len(report["usage"]),step.get("through_last_settlement_s"),report.get("stopped",""))
        if report.get("stopped"):break

def main():
    assert sys.argv[1:]==["--fresh-fiction"]
    material=check_scope()
    provider=Trial({s:v[0] for s,v in SCENES.items()})
    provider.meter_prefix="p090"
    ctl=dict(release=runtime.verify()["release_id"],ingest_s=[],categories=Counter())
    report=dict(release=ctl["release"],material=material,turns={},usage=[])
    checks=[]
    with provision(extra_members=45,supervised=True,hybrid=True,index_checks=checks) as (config,b,*_):
        cfg=dict(config,org=provider.org)
        with runtime.services(cfg) as org:
            actors=init(org,b)
            worker=runtime.Worker(org.db,org.wk,org.graph)
            ctl["association"]=graph_probe(org,b,worker)
            for start in (0,5000):
                ctl["ingest_s"].append(populate(org,worker,actors,start,start+5000,ctl))
            ctl["index"]=compare_index(org,checks[0])
            assert ctl["index"]["matches"] and ctl["index"]["expected"]==10003
            tickets={s:session(org,s,"org","bench","","","") for s in b}
            ctl["tests"]=[]
            for n in (10,50,10,50):
                r=exercise(org,tickets,n,"mixed")
                ctl["tests"].append(r)
                save("controls",ctl)
                log("load",n,r["search_p95"],r["task_p95"],r["fits"])
                assert not r["errors"] and r["ok"]==50 and r["requests"]==49
            ids=seed(org,worker,{"old":"sim10","shift":"sim10"})
            ctl["ready"]=compare_index(org,checks[0])
            save("controls",ctl)
            assert ctl["ready"]["matches"] and ctl["ready"]["rrf"]>0 and not ledger(org)
            labels=identities(org,ids)
            assert len(set(labels.values()))==len(FACTS)
            log("fresh index ready",ctl["ready"]["distinct"])
            with tempfile.TemporaryDirectory(prefix="xz90-",dir="C:/ProgramData") as folder:
                with (LAB/"p090-live.lock").open("x",encoding="ascii") as h:h.write(material)
                first=provider.account_sample()
                scenario(org,worker,ids,cfg,provider,folder,report,labels)
                for key,wait in (("immediate",0),("delayed",20)):
                    time.sleep(wait)
                    sample=provider.account_sample()
                    report[key]=str(first-sample) if first is not None and sample is not None else None
                    save("live",report)
    save("controls",dict(ctl,closed=True))
    save("live",dict(report,closed=True))
if __name__=="__main__":main()
