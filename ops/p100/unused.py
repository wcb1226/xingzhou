"""P100 independent ledger for exactly two never-submitted controls after a permission wait."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from live import (LAB,OUT,ROOT,HERE,APP,RELEASE,SCENES,FACTS,Supervisor,Observed,control,runtime,
                  provision,check,rows,ledger,populate,seed,compare_index,identities,interact,collect,read,save,
                  graph_check,pin,log,failure,Counter,tempfile,json)
NAMES=("other","sim11")
LOCK=LAB/"p100-unsent.lock"
class Remaining(Supervisor):
    meter_prefix="p100u"
    def settings(self,org,cfg):
        check(LOCK.is_file() and cfg["subject"] in NAMES and not self.bound.intersection([cfg["subject"]]))
        return super().settings(org,cfg)

def preflight():
    assert sys.argv[1:]==["--only-unused"] and __debug__
    previous=read(LAB/"p100-live.json")
    assert previous["closed"] and previous["active"]=="sim9" and previous["stopped"]["kind"]=="time_limit"
    assert (LAB/"p100-live.lock").read_text()==previous["scope"]==pin(OUT/"scope.json")
    assert list(previous["turns"])==list(SCENES)[:-2] and tuple(SCENES)[-2:]==NAMES
    assert all(r["status"]=="accounted" and r["subject"] not in NAMES for r in previous["usage"])
    assert len({r["receipt"] for r in previous["usage"]})==len(previous["usage"])
    assert read(LAB/"p100-pause.json")["counters"]["last_event"]=="approval/asked"
    for f,h in read(OUT/"scope.json")["scripts"].items():assert pin(ROOT/f)==h
    assert runtime.verify()==read(OUT.parent/"P099/release.json")
    assert not any((LAB/("meter-p100-"+name+".json")).exists() for name in NAMES)
    assert not any(LAB.glob("meter-p100u-*")) and not LOCK.exists() and not (LAB/"p100-unsent.json").exists()
    return dict(only_unsent=NAMES,first_scope=previous["scope"],first_receipts=len(previous["usage"]),
                source=pin(Path(__file__)),release=RELEASE)

def test(org,worker,cfg,provider,ids,report):
    labels=identities(org,ids)
    with tempfile.TemporaryDirectory(prefix="xz100-",dir="C:/ProgramData") as tmp:
        folder=Path(tmp)
        with LOCK.open("x",encoding="ascii") as f:f.write(pin(OUT/"unused-scope.json"))
        for name in reversed(NAMES):
            step=report["turns"][name]={"trace":[]}
            report["active"]=name
            save("unsent",report)
            try:
                view=Observed(org,step,labels,provider,name)
                interact(view,provider,cfg,folder,name,SCENES[name][0],step)
                provider.ticket=None
                collect(org,ids,name,folder,step)
                mine=[r for r in ledger(org) if r["subject"]==name]
                check(all(r["status"]=="accounted" for r in mine) and len(mine)==view.stats["issued"],"ledger")
                check(not view.stats["rejected"] and any(r["reason"] in ("stop","end_turn") and
                      r["call_kind"]=="conversation" for r in mine),"no_final")
                report.pop("active")
            except Exception as exc:
                report["stopped"]=failure(exc)
            finally:
                provider.ticket=None
                report["usage"]=rows(org)
                save("unsent",report)
            log("fresh control",name,len(report["usage"]),step.get("through_last_settlement_s"),report.get("stopped",""))
            if report.get("stopped"):break

def main():
    scope=preflight()
    path=OUT/"unused-scope.json"
    if not path.exists():
        with path.open("x",encoding="utf8",newline="\n") as h:h.write(json.dumps(scope,indent=2)+"\n")
    assert read(path)==json.loads(json.dumps(scope))
    provider=Remaining()
    checks=[]
    report=dict(release=RELEASE,scope=pin(path),turns={},usage=[])
    ctl=report["control"]=dict(categories=Counter())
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
            ctl["ingest_s"]=populate(org,worker,actors,0,10000,ctl)
            ids=seed(org,worker,{"v1":"sim30","v2":"sim30"})
            ctl["ready"]=compare_index(org,checks[0])
            assert ctl["ready"]["matches"] and ctl["ready"]["expected"]==10000+len(FACTS) and not ledger(org)
            log("unused controls ready",ctl["ready"]["distinct"])
            test(org,worker,cfg,provider,ids,report)
            report["usage"]=rows(org)
            save("unsent",report)
            if not report.get("stopped"):
                ctl["projection"]=graph_check(org,worker)
    save("unsent",dict(report,closed=True))

if __name__=="__main__":
    try:main()
    except Exception as e:
        log("operator stopped",failure(e))
        sys.exit(1)
