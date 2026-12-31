"""Independent P089 supervision only. No replay flag, no host configuration or API listener of its own."""
from pathlib import Path
import os,sys,json,hashlib,time,tempfile
from collections import Counter
ROOT=Path(__file__).resolve().parents[2]
DIST=ROOT/".lab/p089-dist"
sys.path[:0]=[str(DIST/"ops"),str(ROOT/".lab/p070-deps"),str(ROOT/"contracts"),
              str(ROOT/"contracts/p089"),str(ROOT/"ops/p088")]
import runtime
from channels import init,session
from scale import load,save
from flash import Trial,ledger,interact,evidence,check,log,provision,audit
from assembly import seed,graph_probe,compare_index,weight
from hybrid import phrasing,exercise
from cases import SCENES,REMOVED,PREVIOUS,UNAPPROVED

def precheck():
    audit()
    exp=json.loads((ROOT/"docs/evidence/P089/scope.json").read_bytes())
    content=(ROOT/"contracts/p089/cases.py").read_text(encoding="utf-8")
    check(hashlib.sha256(content.encode()).hexdigest()==exp["cases_sha256"])
    check(exp["separate_paid_synthetic_run_approved"] and exp["scenes"]==len(SCENES))
    check(runtime.ROOT.resolve()==DIST.resolve() and runtime.verify()["release_id"]=="0.26.0-rc.13")
    check(not any((ROOT/p).exists() for p in (".lab/p089-live.lock",".lab/p089-live.json","docs/evidence/P089/flash.json")))
    check(not any((ROOT/".lab").glob("meter-p089-*.json")))
    return exp["cases_sha256"]

def evidence_checks(org,b,worker,kb,report,audit_index):
    t={k:session(org,k,"org","bench","","","") for k in b}
    baseline=report["oral"]=phrasing(org,t,10)
    for n in (10,50):
        report[str(n)]=exercise(org,t,n,"mixed")
    save("controls",report)
    check(not report["oral"]["errors"] and not report["50"]["errors"] and not report["10"]["errors"])
    check(org.wk.capabilities[kb]["keywords"] and org.wk.capabilities[kb]["vector"])
    report["index"]=compare_index(org,audit_index)
    log("coverage",report["index"])
    save("controls",report)
    check(report["index"]["matches"],"index_mismatch")
    # Compare native knobs on development questions only, before adding the blind cases.
    # Retain defaults on a tie, any error, or a loss on ordinary mixed usage.
    weights=(0.7,0.3,60)
    best=baseline["top5"]
    for trial in ((0.55,0.45,45),(0.5,0.5,60)):
        weight(org,b,*trial)
        arm={"oral":phrasing(org,t,10),"mixed":exercise(org,t,10,"mixed")}
        arm["index"]=compare_index(org,audit_index)
        report.setdefault("comparison",{})[str(trial)]=arm
        log("weights",trial,arm["oral"]["top5"],arm["mixed"]["fits"],arm["index"]["rrf"])
        if (arm["oral"]["top5"]>best and not arm["mixed"]["errors"] and not arm["oral"]["errors"]
                and arm["mixed"]["fits"]>=report["10"]["fits"] and arm["index"]["matches"]
                and arm["mixed"]["task_p95"]<=1.25*report["10"]["task_p95"]):
            weights=trial
            best=arm["oral"]["top5"]
        save("controls",report)
    weight(org,b,*weights)
    report["selected"]=weights
    save("controls",report)

def verify_balance(provider,before,report):
    after=provider.account_sample()
    report["account_delta_cny"]=str(before-after) if after is not None and before is not None else None

def run():
    assert sys.argv[1:]==["--fresh-synthetic"]
    material=precheck()
    provider=Trial({s:v[0] for s,v in SCENES.items()})
    provider.meter_prefix="p089"
    ctl=dict(ingest_s=[],categories=Counter(),release=runtime.verify()["release_id"])
    report=dict(release=ctl["release"],material=material,turns={},usage=[])
    first=None
    checks=[]
    with provision(extra_members=45,supervised=True,hybrid=True,index_checks=checks) as (config,b,*_):
        cfg=dict(config,org=provider.org)
        with runtime.services(cfg) as org:
            init(org,b)
            ctl["association"]=graph_probe(org,b,runtime.Worker(org.db,org.wk,org.graph))
            save("controls",ctl)
            check(compare_index(org,checks[0])["matches"],"initial_index")
            weight(org,["sim39"],0.7,0.3,60)
            log("relation controls complete")
            worker,kb=load(org,b,ctl)
            evidence_checks(org,b,worker,kb,ctl,checks[0])
            ids=seed(org,worker)
            ctl["seed_index"]=compare_index(org,checks[0])
            save("controls",ctl)
            check(ctl["seed_index"]["matches"],"fresh_index")
            log("fresh corpus ready")
            check(not ledger(org))
            with tempfile.TemporaryDirectory(prefix="xz89-",dir="C:/ProgramData") as folder:
                with (ROOT/".lab/p089-live.lock").open("x",encoding="ascii") as lock:
                    lock.write(material)
                first=provider.account_sample()
                for s,prompt in provider.scenes.items():
                    step=report["turns"][s]={"trace":[]}
                    report["active"]=s
                    save("live",report)
                    try:
                        interact(org,provider,cfg,Path(folder),s,prompt,step)
                    except Exception as exc:
                        report["stopped"]=dict(subject=s,reason=getattr(exc,"code",type(exc).__name__))
                    try:
                        report["usage"]=ledger(org)
                        step.update(evidence(org,s,ids))
                        if any(v["status"]!="accounted" for v in report["usage"]):
                            report["stopped"]=dict(subject=s,reason="unsettled")
                        if set(step["opened"]) & (REMOVED|UNAPPROVED|set(PREVIOUS.values())) or (s=="other" and step["opened"]):
                            report["stopped"]=dict(subject=s,reason="visibility")
                        if not any(v["subject"]==s and v["reason"] in ("end_turn","stop") and v["call_kind"]=="conversation" for v in report["usage"]):
                            report.setdefault("stopped",dict(subject=s,reason="no_final"))
                    except Exception as exc:
                        report["stopped"]=dict(subject=s,reason="snapshot_"+type(exc).__name__)
                    if "stopped" not in report:report.pop("active",None)
                    save("live",report)
                    log("observed",s,len(report["usage"]),step.get("through_last_settlement_s"),report.get("stopped",""))
                    if report.get("stopped"):break
                verify_balance(provider,first,report)
                save("live",report)
    report["closed"]=True
    save("live",report)
    save("controls",dict(ctl,closed=True))

if __name__=="__main__":run()
