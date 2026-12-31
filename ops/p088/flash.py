"""Per-run operator. Input can only be the new, fixed fictional set. No browser credential."""
from pathlib import Path
import os,sys,secrets,tempfile,logging,json
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"contracts/p088"))
from bench import runtime,check,now,digest,CASES,provision,run,audit,save,fixture,log
from dialogue import interact,evidence,ledger
SCENES={k:v[0] for k,v in CASES.items()}


class Trial:
    def __init__(self,scenes=None):
        self.scenes=SCENES if scenes is None else scenes
        self.__credential=os.environ.pop("DEEPSEEK_API_KEY","")
        check(bool(self.__credential),"missing_operator_credential")
        self.org="synthetic-trial-"+secrets.token_hex(16)
        self.bound=set()
    def account_sample(self):
        """Only an optional reconciliation aid. Never serialize the absolute balance."""
        import httpx
        from decimal import Decimal
        try:
            r=httpx.get("https://api.deepseek.com/user/balance",
                        headers={"Authorization":"Bearer "+self.__credential},
                        timeout=10,trust_env=False,follow_redirects=False)
            r.raise_for_status()
            return next(Decimal(v["total_balance"]) for v in r.json()["balance_infos"] if v["currency"]=="CNY")
        except Exception:
            return None

    def settings(self,org,config):
        subject=config["subject"]
        check(org.db.org==self.org and config["workspace"]=="desk" and subject in self.scenes
              and subject not in self.bound and config["mode"]=="synthetic-only" and config["domain"]=="org")
        check(not Path(config["space"]).exists())
        self.bound.add(subject)
        target="https://api.deepseek.com"
        policy=runtime.policy("http://127.0.0.1:1")
        # Costs use conservative peak rates, in 1/100,000,000 CNY.
        return dict(policy,simulation=False,origin=target,it_hosts=["api.deepseek.com"],credential=self.__credential,
            operator_no_cap=True,external_requests=None,pricing=dict(input=200,cache=4,output=800,version="20261225-peak-e8"),
            all=dict(requests=None,amount=None,parallel=4),member=dict(requests=None,amount=None,parallel=3))
    def attach(self,org,ticket,cfg):
        with org.db.read() as tx:
            actor=tx.get("binding",ticket["subject"])
            check(tx.org==self.org and actor["issuer"]=="synthetic" and actor["model"]=="deepseek-flash")
            check(all(x["issuer"]=="synthetic" for x in tx.items("binding").values()))
            check(all(x["status"]=="accounted" for x in tx.items("usage").values()),"unsettled")
        cfg["isolated_grant"]=dict(org=self.org,subject=ticket["subject"],workspace=ticket["workspace"],
            model=actor["model"],domain="org",epoch=ticket["epoch"],scope=ticket["scopeStamp"],
            question=self.scenes[ticket["subject"]],distill=ticket["subject"]=="author",expires=now()+600)



def campaign():
    audit()
    lock=ROOT/".lab/p088-live.lock"
    check(not lock.exists() and not (ROOT/".lab/p088-live.json").exists()
          and not (ROOT/"docs/evidence/P088/flash.json").exists(),"sealed")
    provider=Trial()
    report=dict(material=digest(CASES),turns={},usage=[],release=runtime.verify()["release_id"])
    with provision(extra_members=45,supervised=True) as (cfg,bindings,*_),tempfile.TemporaryDirectory(prefix="xz88-",dir="C:/ProgramData") as tmp:
        cfg=dict(cfg,org=provider.org)
        def live(org,worker,author,ids):
            check(not ledger(org))
            with lock.open("x",encoding="ascii") as f:f.write(digest(CASES))
            for s,prompt in SCENES.items():
                if s=="sim4":
                    fixture(org,worker,author,ids,["version2"])
                step=report["turns"][s]={"trace":[]}
                try:
                    interact(org,provider,cfg,Path(tmp),s,prompt,step)
                except Exception as e:
                    report["stopped"]=dict(subject=s,reason=getattr(e,"code",type(e).__name__))
                finally:
                    step.update(evidence(org,s,ids))
                    rows=ledger(org)
                    report["usage"]=rows
                    if any(r["status"]!="accounted" for r in rows):
                        report["stopped"]=dict(subject=s,reason="unsettled")
                    if set(step["opened"]) & {"withdraw","restricted","prior"} or (s=="other" and step["opened"]):
                        report["stopped"]=dict(subject=s,reason="visibility")
                    save("live",report)
                    log("settled",s,len(rows),report.get("stopped",""))
                if report.get("stopped"):break
        run(cfg,bindings,live)
    log("campaign finished")

if __name__=="__main__":
    check(sys.argv[1:]==["--approved-fiction-only"])
    campaign()
