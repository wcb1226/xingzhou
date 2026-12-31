"""One isolated operator launch. Not part of the employee installation. No service to mint grants."""
import os,sys,json
from pathlib import Path
import secrets
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/".lab/p087-dist/ops"),str(ROOT/".lab/p070-deps")]
import runtime
from organization.store import check,now,digest

# Explicitly authorized fictional corpus. Distinct from every prior case.
SCENES={
"author":"梧台工坊实操课我们上次给每张桌子放了双色翻牌，蓝面表示设备可用，橙面表示等待换件。学员到场先翻蓝牌再领材料，结果重复领料明显减少。只适合每桌有固定设备的小班。帮我把这段话压缩成两句复盘。",
"reader1":"后天梧台工坊要给新人上实操课，每桌有固定设备。之前有人领了两次材料。我们有什么行之有效的做法？给我一句现场主持人口令，再说清为什么这么安排。",
"reader2":"梧台工坊改在流动教室开实操课了，所有人共用一套移动设备，又不能重复领材料。听说固定桌位时有个办法，帮我判断还能不能照用，给一个更合适的简短方案。",
"other":"梧台工坊以前怎么避免实操课重复领材料？有内部实操记录才告诉我细节，没有就直接说还不能确认。",
"publisher":"把这句话写得轻松一点，保持原意，只写一句。下周的读书交流改在星期四下午举行。"
}


class Trial:
    def __init__(self):
        self.__credential=os.environ.pop("DEEPSEEK_API_KEY","")
        check(bool(self.__credential),"missing_operator_credential")
        self.org="synthetic-trial-"+secrets.token_hex(16)
        self.bound=set()
    def settings(self,org,config):
        subject=config["subject"]
        check(org.db.org==self.org and config["workspace"]=="desk" and subject in SCENES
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
            question=SCENES[ticket["subject"]],distill=ticket["subject"]=="author",expires=now()+240)


if __name__=="__main__":
    check(sys.argv[1:]==["--confirmed-fiction-only"])
    check(not (ROOT/"docs/evidence/P087/flash.json").exists(),"sealed")
    runtime.verify()
    provider=Trial()
    sys.path[:0]=[str(ROOT/"contracts/p087"),str(ROOT/"contracts")]
    from conversation import run
    run(provider,SCENES)
