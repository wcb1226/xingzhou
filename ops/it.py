"""Trusted host controls. No route, DSH command, session token or billing provider on the client."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import runtime,control,central
from organization import accounts,credit,temporal,wallet
from organization.store import check,now


def administer(config,operation,**values):
    """IT supplies a verified operator and input. Do not print account and database config."""
    if operation=="pair_legacy":
        # Frozen, already backed-up offline copy only. No service or client route calls this.
        from organization.drive import attach
        check(config["domain"]=="org" and config.get("drive") and values.get("checkpoint"))
        with runtime.services(dict(config,drive=None)) as org:
            attach(org,config["drive"],legacy_checkpoint=values["checkpoint"])
            return dict(status="paired")
    with runtime.services(config) as org:
        if operation=="health":
            from organization.operations import backlog,drive_health
            with org.db.read() as tx:
                return dict(backlog(tx),drive=drive_health(tx,getattr(org,"drive",None)),timeline_configured=bool(config.get("graphiti")))
        if operation=="verify_drive":
            from organization.drive import verify_volume
            with org.db.read() as tx:
                verify_volume(org,tx)
            return dict(status="verified")
        if operation=="enroll":
            check(values["binding"]["issuer"]==config.get("issuer","synthetic"))
            return control.bind(org,**values)
        if operation=="disable":
            return control.revoke(org.db,values["subject"])
        if operation=="account":
            return accounts.provision(org.db,**values)
        if operation=="timeline_rule":
            return control.timeline_rule(org,**values)
        if operation=="withdraw_model":
            return control.withdraw_reference(org.db,**values)
        if operation=="permit_model":
            return control.allow_reference(org.db,**values)
        if operation=="summaries":
            return control.summary_rule(org,**values)
        if operation=="provision":
            org.graph.provision()
            if config.get("graphiti"):
                # Optional native indexes for the derived partition. Never drop existing schemas.
                from neo4j import GraphDatabase
                cfg=config["graphiti"]
                with GraphDatabase.driver(cfg["bolt"],auth=tuple(cfg["neo_auth"])) as driver:
                    for statement in (
                        "CREATE INDEX xz_time_entity IF NOT EXISTS FOR (n:Entity) ON (n.uuid)",
                        "CREATE INDEX xz_time_episode IF NOT EXISTS FOR (n:Episodic) ON (n.uuid)",
                        "CREATE INDEX xz_time_fact IF NOT EXISTS FOR ()-[e:RELATES_TO]-() ON (e.uuid)"):
                        driver.execute_query(statement,database_=cfg.get("database","neo4j"))
            return
        with org.db.tx() as tx:
            check(not tx.get("restore","hold"),"pending_recovery")
            if operation=="transfer_team":
                # IT-only continuity for a discontinued owner. No new membership or file rights.
                from organization.collaboration import team_ok,directory
                from organization.store import uid
                team=tx.get("team",values["team"])
                new=values["successor"]
                member=tx.get("binding",new)
                old=tx.get("binding",values["owner"])
                check(team and old and member and old["issuer"]==member["issuer"]
                      and old["wk_org"]==member["wk_org"] and team["owner"]==values["owner"]
                      and new!=team["owner"] and team["revision"]==values["revision"],"stale")
                check(team_ok(team,directory(tx,member),new))
                tx.put("team",team["id"],dict(team,owner=new,revision=team["revision"]+1))
                tx.put("team_transfer",uid(),dict(team=team["id"],before=team["owner"],after=new,at=now()))
                return dict(status="transferred")
            if operation=="time":
                return temporal.authorize(tx,**values)
            if operation=="forget_time":
                return temporal.withdraw(tx,**values)
            if operation=="pause_time":
                check(type(values["paused"]) is bool)
                tx.put("cursor","time_paused",values["paused"])
                return
            if operation=="rebuild":
                return temporal.rebuild(tx)
            if operation=="quota":
                check(values["mode"] in ("company","simulation"))
                check(values["mode"]!="simulation" or config["mode"]=="synthetic-only")
                rate=values["rate"]
                check(rate["version"] and all(type(rate[x]) is int and rate[x]>0 for x in ("input","output","cache")))
                check(values["start"]<values["end"])
                tx.put("finance","enabled",True)
                tx.put("finance","mode",values["mode"])
                tx.put("finance","rate",rate)
                tx.put("finance","period",[values["start"],values["end"]])
                return
            if operation=="allocate":
                who=values["subject"]
                check(tx.get("binding",who)["enabled"])
                ref=values["ref"]
                request=tx.get("supplement",ref)
                if request:
                    check(request["subject"]==who)
                    tx.put("supplement",ref,dict(request,state="allocated"))
                return wallet.allocate(tx,who,"company",values["amount"],ref,values["until"])
            if operation=="refund":
                return wallet.refund(tx,admin=True,**values)
            if operation=="reconcile":
                return wallet.reconcile(tx,**values)
            if operation=="preview":
                return credit.preview(tx,**values)
            if operation=="status":
                review={i:dict(state=r["status"],kind=r.get("call_kind"),age_seconds=max(0,now()-r["at"]),
                               stage=(r.get("connection") or {}).get("delivery","unknown"),
                               reserved_ceiling=r["amount"]) for i,r in tx.items("usage").items()
                        if r["status"] not in ("accounted","reconciled","not_submitted")}
                return dict(pending=len(tx.items("temporal_pending")),failed=len(tx.items("temporal_fail")),
                    projections=len(tx.items("temporal_view")),backup_hold=bool(tx.get("restore","hold")),
                    requests={k:v for k,v in tx.items("supplement").items() if v["state"]=="requested"},
                    unsettled=list(review),reconciliation=review,
                    differences=list(tx.items("finance_review")))
            check(False)


def serve(config,authority):
    """Only the managed host supplies the local approval decision for each exact body."""
    check(config["mode"]=="managed-trial" and config["issuer"] and callable(authority))
    from provider import Flash
    provider=Flash(config["credential"],authority,**config["model_budget"])
    central.serve(config,provider)
