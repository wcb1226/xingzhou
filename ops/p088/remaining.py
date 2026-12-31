"""Independent, fresh stack for the five explicitly unsent questions. No replay or ledger edits."""
import sys,json,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/"contracts/p088"),str(Path(__file__).resolve().parent)]
import hybrid
from flash import Trial,check,runtime,CASES,digest,log,ledger,save,fixture,interact,evidence,audit
from material import EXAMPLES

def reconcile():
    audit()
    history=json.loads((ROOT/".lab/p088-live.json").read_text(encoding="utf8"))
    assert history["material"]==digest(CASES)==(ROOT/".lab/p088-live.lock").read_text(encoding="ascii")
    assert history["stopped"]==dict(subject="sim3",reason="unsettled")
    assert list(history["turns"])==list(CASES)[:6]
    paid=[r for r in history["usage"] if r["status"]=="accounted"]
    pending=[r for r in history["usage"] if r["status"]!="accounted"]
    check(len(paid)==44 and len(pending)==1)
    check(sum(r["amount"] for r in paid)==42647616)
    check(all((r["input"]-r["cache"])*200+r["cache"]*4+r["output"]*800==r["amount"] for r in paid))
    item=pending[0]
    check(item["phase"]=="before_headers" and item["fault"]=="ConnectError" and item["subject"]=="sim3")
    check(all(item[k] is None for k in ("first_ms","upstream_status","input","output","cache")))
    remaining={k:CASES[k][0] for k in ("sim4","sim5","sim6","sim7","other")}
    check(not set(remaining).intersection(history["turns"]) and
          not set(remaining).intersection(x["subject"] for x in history["usage"]))
    return remaining

class Final(Trial):
    def remaining(self,org,cfg,worker):
        check(runtime.ROOT.resolve()==(ROOT/".lab/p088-final").resolve() and not ledger(org))
        with org.db.read() as tx:
            author=dict(tx.get("binding","author"),subject="author")
        ids={}
        fixture(org,worker,author,ids,list(EXAMPLES))
        with org.db.read() as tx:
            check(tx.get("version",ids["current"])["state"]=="replaced")
            check(tx.get("version",ids["version2"])["state"]=="active")
            check(not tx.get("version",ids["restricted"]).get("approval"))
        report=dict(material=digest(CASES),release=runtime.verify()["release_id"],turns={},usage=[])
        with (ROOT/".lab/p088-remaining.lock").open("x",encoding="ascii") as out:
            out.write(digest(self.scenes))
        with tempfile.TemporaryDirectory(prefix="xz88b-",dir="C:/ProgramData") as tmp:
            for s,prompt in self.scenes.items():
                step=report["turns"][s]={"trace":[]}
                try:
                    interact(org,self,cfg,Path(tmp),s,prompt,step)
                except Exception as e:
                    report["stopped"]=dict(subject=s,reason=getattr(e,"code",type(e).__name__))
                finally:
                    step.update(evidence(org,s,ids))
                    report["usage"]=ledger(org)
                    if any(r["status"]!="accounted" for r in report["usage"]):
                        report["stopped"]=dict(subject=s,reason="unsettled")
                    if set(step["opened"]) & {"prior","current","withdraw","restricted"} or (s=="other" and step["opened"]):
                        report["stopped"]=dict(subject=s,reason="visibility")
                    save("remaining",report)
                    log("settled",s,len(report["usage"]),report.get("stopped",""))
                if report.get("stopped"):break

if __name__=="__main__":
    scenes=reconcile()
    check(sys.argv[1:]==["--approved-unsent-only"])
    check(not any((ROOT/k).exists() for k in (".lab/p088-remaining.lock",".lab/p088-remaining.json",
          "docs/evidence/P088/remaining.json")),"sealed")
    hybrid.run(Final(scenes))
