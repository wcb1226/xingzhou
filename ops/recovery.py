"""Offline authority transfer with explicit IT issuer pinning. No model, HTTP endpoint or service credentials.
A consistent native backup of all stores and a current trusted checkpoint are still required.
"""
from organization.store import check, now, digest, records, select
from organization.processing import inspect_version

# Short-lived disclosures and bearer grants may not be revived on another host.
TRANSIENT = {"ticket","consent","attempt","temporal_view","temporal_fail","stamp","workspace_scope","reference","clearance","restore"}


def validate_issuer(data,issuer):
    allowed={"synthetic","sim"} if issuer is None else {issuer}
    check(issuer is None or (isinstance(issuer,str) and bool(issuer.strip())))
    check(all(b["issuer"] in allowed for b in data.get("binding",{}).values()),"issuer_mismatch")


def snapshot(db,*,issuer=None):
    """Quiesce writers first. Includes new durable record families automatically."""
    with db.tx() as tx:
        check(not tx.get("restore","hold"),"pending_recovery")
        content={k:tx.items(k) for k in sorted(set(tx.buckets())-TRANSIENT)}
        validate_issuer(content,issuer)
        point=dict(schema=2,org=tx.org,content=content)
        return dict(point,checksum=digest(point))


def paired_snapshot(org,*,issuer=None):
    """Offline only. After this returns copy the entire frozen volume including both markers."""
    from organization.drive import verify_volume
    with org.db.read() as tx:
        verify_volume(org,tx)
    point=snapshot(org.db,issuer=issuer)
    # Older snapshots may predate cancellation cleanup. Do not silently carry that
    # temporary copy forward into a new paired backup.
    data=point["content"]
    for key in list(data.get("staging",{})):
        if data.get("version",{}).get(key,{}).get("state")=="withdrawn":
            del data["staging"][key]
    point["checksum"]=digest({k:point[k] for k in ("schema","org","content")})
    if point["content"].get("drive_meta",{}).get("volume"):
        org.drive.check_id()
        check(org.drive.marker(".xz-point",point["checksum"])==point["checksum"],"drive_checkpoint")
    return point


def recover_empty(db,backup,latest,*,issuer=None):
    """latest comes from a separate trusted record of the last frozen source, never the archive."""
    point={k:backup[k] for k in ("schema","org","content")}
    data=point["content"]
    check(point["schema"]==2 and point["org"]==db.org and digest(point)==backup["checksum"])
    check(latest==backup["checksum"] and not TRANSIENT.intersection(data),"read_only_pending_reconciliation")
    validate_issuer(data,issuer)
    with db.tx() as tx:
        check(not tx.cx.scalar(select(records.c.org).where(records.c.org==db.org).limit(1)))
        tx.put("restore","hold",latest)
        for bucket,items in data.items():
            for key,value in items.items():
                if bucket=="binding":
                    value=dict(value,restore_enabled=value["enabled"],enabled=False)
                elif bucket=="version" and value["state"]=="uploading":
                    value=dict(value,state="reconcile")
                elif bucket=="usage" and value["status"]=="reserved":
                    value=dict(value,status="reconcile")
                elif bucket=="capture_job" and value["state"] in ("sent","claimed","settled"):
                    value=dict(value,state="reconcile")
                    value.pop("candidate",None)
                tx.put(bucket,key,value)
        for k,v in (("neo",0),("retry",0),("resume_at",0)):
            tx.put("cursor",k,v)
        tx.bump("sources")


def correspondence(row,observed):
    """Candidate locations for IT only. Never silently rebind a citation or its permissions."""
    from collections import Counter
    prior=[row["chunks"][i][1] for i in row["order"]]
    current=[observed["chunks"][i][1] for i in observed["order"]]
    if prior!=current:
        return None
    counts=Counter(prior)
    pairs={}
    for i,old in enumerate(row["order"]):
        new=observed["order"][i]
        if old!=new and counts[prior[i]]!=1:
            return None
        pairs[old]=new
    return pairs


def verify_recovery(org,latest):
    """Before starting workers, check restored objects and replay into an isolated graph."""
    from organization.processing import Worker
    with org.db.read() as tx:
        check(latest and tx.get("restore","hold")==latest,"pending_recovery")
        check(not any(v["enabled"] for v in tx.items("binding").values()))
        from organization.drive import verify_volume
        verify_volume(org,tx)
        rows=tx.items("version")
        generation=tx.get("epoch","catalog",0)
        slots=tx.items("practice_slots")
        for key,group in slots.items():
            heads=tx.many("practice_head",group)
            events=tx.many("practice_event",group.values())
            check(all(i in events and events[i]==heads.get(h) and events[i]["version"]==key
                      for h,i in group.items()),"practice_mismatch")
        # A pending job must not be repeated simply because the app restarted.
        check(not tx.items("memory_intent"),"reconcile")
    count=0
    for row in rows.values():
        if row["state"] not in ("active","ready"):
            continue
        observed=inspect_version(org.wk,row)
        check(observed and correspondence(row,observed) is not None,"source_mismatch")
        check(row["order"]==observed["order"] and row["chunks"]==observed["chunks"],"reanchor_required")
        count+=1
    check(Worker(org.db,org.wk,org.graph).replay(),"pending_review")
    with org.db.tx() as tx:
        check(tx.get("restore","hold")==latest and tx.get("epoch","catalog",0)==generation and
              tx.get("cursor","neo",0)==tx.get("epoch","outbox",0),"stale")
        from organization.temporal import rebuild
        rebuild(tx)
        if tx.get("drive_meta","volume"):
            check(org.drive.marker(".xz-point")==latest,"drive_checkpoint")
            tx.put("drive_meta","recovered_at",now())
        tx.drop("restore","hold")
    return dict(verified_versions=count,practice_versions=len(slots),members_enabled=0)
