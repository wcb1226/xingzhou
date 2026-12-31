"""Trusted supervisor API. Only the host may supply the live credential and exact-body authorizer."""
from organization.store import check, now, digest
from clearance import Refused

ORIGIN="https://api.deepseek.com"
PURPOSES=("conversation","session-title","compaction","auxiliary","personal-memory","distillation",
          "search","fetch","file-upload","file-delete")
FIELDS=("epoch","subject","workspace","scope","domain","model")


class Flash:
    def __init__(self,secret,approve,*,until,pricing,total,member,tools=None):
        check(callable(approve) and secret and until>now())
        for limit in (total,member):
            check(all(type(limit[k]) is int and limit[k]>0 for k in ("amount","parallel","requests")))
        check(pricing["version"] and all(type(pricing[k]) is int and pricing[k]>0 for k in ("input","output","cache")))
        tools=dict(tools or {})
        check(set(tools)<=set(("search","fetch")) and all(type(n) is int and n>0 for n in tools.values()),"tariff")
        self.base=dict(tools=tools,simulation=False,credential=secret,origin=ORIGIN,it_hosts=["api.deepseek.com"],
                       model="deepseek-flash",pricing=dict(pricing),context=1048576,max_output=393216,
                       all=dict(total),member=dict(member))
        self.until,self.approve=until,approve

    def settings(self,org,config):
        check(config["org"]==org.db.org and config["domain"] in ("personal","org"))
        synthetic=config["mode"]=="synthetic-only"
        issuer="synthetic" if synthetic else config["issuer"]
        check(synthetic or (config["mode"]=="managed-trial" and issuer and issuer!="synthetic"))
        principal=(config["subject"],config["workspace"],config["domain"],issuer)
        with org.db.read() as tx:
            bound=tx.get("binding",principal[0])
            check(bound and bound.get("enabled") and bound["issuer"]==issuer and bound["model"]==self.base["model"])
        def authorize(tx,u,raw,purpose,*,resource=None):
            fields={k:u[k] for k in FIELDS}
            if (now()>=self.until or principal!=(u["subject"],u["workspace"],u["domain"],u["issuer"])
                    or purpose not in PURPOSES):
                raise Refused("scope","authorization")
            # A synchronous, local IT decision. No network or mutable request in this callback.
            key=digest(raw)
            grant=dict(fields,target=ORIGIN,purpose=purpose,expires=min(self.until,now()+30))
            if resource is not None: grant["resource"]=resource
            if self.approve(dict(grant,issuer=issuer,organization=tx.org,fingerprint=key),raw) is not True:
                raise Refused("unapproved","authorization")
            tx.put("clearance",key,grant)
        return dict(self.base,authorize=authorize,protected=[])

    def managed_settings(self,org,config):
        """Shared gateway. Membership and model scope come only from a live role ticket."""
        check(config["org"]==org.db.org)
        issuer="synthetic" if config["mode"]=="synthetic-only" else config["issuer"]
        check(issuer and (issuer!="synthetic" or config["mode"]=="synthetic-only"))
        def authorize(tx,u,raw,purpose,*,resource=None):
            if (now()>=self.until or u["issuer"]!=issuer or
                (purpose not in PURPOSES and not (purpose=="processing" and u["domain"]=="processing"))):
                raise Refused("scope","authorization")
            key=digest(raw)
            grant=dict({k:u[k] for k in FIELDS},target=ORIGIN,purpose=purpose,expires=min(self.until,now()+30))
            if resource is not None: grant["resource"]=resource
            if self.approve(dict(grant,issuer=issuer,organization=tx.org,fingerprint=key),raw) is not True:
                raise Refused("unapproved","authorization")
            tx.put("clearance",key,grant)
        return dict(self.base,authorize=authorize)

    def attach(self,org,ticket,cfg):
        cfg["protected"].extend(ticket[k] for k in ("model","observer","capture","panel","mcp") if k in ticket)
