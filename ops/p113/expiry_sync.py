"""Trusted supervisor task for a dedicated, expiring, single-library exception.
The site owns its schedule, exclusive provisioning lock and exact native group grant.
No CLI, network endpoint, employee credentials or shared-group revocation.
"""
from dataclasses import dataclass,asdict
import time,re
from contextlib import AbstractContextManager

@dataclass(frozen=True)
class Lease:
    organization:str
    subject:str
    epoch:int
    audience:str
    library:str
    temporary_group:str
    native_tenant:str
    deadline:int

def check(ok):
    if not ok:raise ValueError("lease_mismatch")

def on_due(org,lease,site_lock,approval,administrator):
    """One scheduled job. Retry checks after a lost receipt, never assume removal succeeded.
    site_lock must serialize enrollment, renewal and this revocation for the same native member.
    approval must verify the dedicated grant at the site, including exclusive use of this group.
    """
    from organization.membership import grant
    from organization.store import Denied
    for part in (lease.library,lease.temporary_group,lease.native_tenant):
        check(isinstance(part,str) and re.fullmatch(r"[A-Za-z0-9_-]{1,160}",part))
    check(lease.organization==org.db.org and type(lease.deadline) is int and type(lease.epoch) is int)
    lock=site_lock(lease)
    check(isinstance(lock,AbstractContextManager))
    with lock:
        with org.db.read() as tx:
            b=tx.get("binding",lease.subject)
            check(b and b["enabled"] and not tx.get("restore","hold"))
        if b["epoch"]!=lease.epoch:return "superseded"
        check(str(b["tenant"])==lease.native_tenant and str(b["wk_org"])!=lease.temporary_group)
        check(lease.audience in b["audiences"] and lease.library in b["libraries"])
        check(b.get("targets",{}).get(lease.audience,lease.library)==lease.library)
        check(not any(v==lease.library and k!=lease.audience for k,v in b.get("targets",{}).items()))
        check(b.get("audience_until",{}).get(lease.audience)==lease.deadline)
        if time.time()<lease.deadline:return "not_due"
        decision=approval(asdict(lease))
        check(decision=={"dedicated":True,"authorized":True,"lease":asdict(lease)}
              and decision["dedicated"] is True and decision["authorized"] is True)
        def memberships():
            me=org.wk.api(lease.subject,"auth/me")
            check(str(me["tenant"]["id"])==lease.native_tenant and str(me["user"]["id"])==str(b["wk"]))
            groups=org.wk.api(lease.subject,"organizations")
            if isinstance(groups,dict):groups=groups.get("organizations") or groups.get("list")
            check(isinstance(groups,list))
            return {str(v["id"]) for v in groups}
        if lease.temporary_group in memberships():
            route="organizations/"+lease.temporary_group+"/members/"+lease.native_tenant
            org.wk.api(administrator,route,method="DELETE")
        if lease.temporary_group in memberships():return "membership_still_present"
        try:org.wk.readable(lease.subject,lease.library)
        except Denied as exc:
            if getattr(exc,"stage","")!="native_http_403":return "unverified"
        else:return "other_native_grant"
        # Recheck before advancing the epoch. Lost replies retain the old binding for reconciliation.
        with org.db.tx() as tx:
            check(tx.get("binding",lease.subject)==b and not tx.get("restore","hold"))
            updated=dict(b,libraries=[k for k in b["libraries"] if k!=lease.library],
                         audiences=[x for x in b["audiences"] if x!=lease.audience],
                         targets={k:v for k,v in b.get("targets",{}).items() if k!=lease.audience})
            grant(tx,lease.subject,updated,True)
        return "confirmed"
