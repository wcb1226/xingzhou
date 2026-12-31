"""Offline IT operations. Imported by the managed supervisor, never registered as MCP actions."""
from recovery import paired_snapshot, snapshot, recover_empty, verify_recovery
from organization.store import uid, digest, now, check
from organization.membership import grant, identify
from organization.governance import permit, authorized, issue, space
from organization.retrieval import memory_items


def bind(org, subject, binding):
    check(subject != "@worker" and binding["issuer"] and binding["wk_org"])
    org.wk.verify(dict(binding,subject=subject))
    for kb in binding["libraries"]:
        org.wk.readable(subject,kb)
    with org.db.tx() as tx:
        check(not tx.get("restore","hold"),"pending_recovery")
        old=tx.get("binding",subject)
        if old and old.get("restore_enabled") and old==dict(binding,enabled=False,epoch=old["epoch"],restore_enabled=True):
            # Same verified principal and grants, keep historical feedback attribution.
            tx.put("binding",subject,dict(binding,enabled=True,epoch=old["epoch"]))
            return
        if old and old["enabled"] and old==dict(binding,enabled=True,epoch=old["epoch"]):
            return
        grant(tx,subject,binding)


def revoke(db,subject):
    with db.tx() as tx:
        binding=tx.get("binding",subject)
        check(binding)
        grant(tx,subject,binding,False)


def memory_permit(binding):
    """Explicit approval includes session history and auxiliary model use."""
    r=binding.get("local_memory") or {}
    if (r.get("enabled") is True and r.get("purpose")=="personal-memory" and
            r.get("history") is True and r.get("model")==binding.get("model") and
            r.get("model")=="deepseek-flash" and r.get("evidence") and
            type(r.get("until")) is int and r["until"]>now()):
        return r["until"]
    return 0


def session(org, subject, domain, workspace, directory, gateway, organization, *, fresh_context=False, personal_memory=False):
    if domain=="org":
        with org.db.read() as tx:
            binding=tx.get("binding",subject)
            check(binding and binding["enabled"])
        org.wk.verify(dict(binding,subject=subject))
    with org.db.tx() as tx:
        if domain=="org":
            check(tx.get("binding",subject)==binding,"stale")
        previous=None
        if domain=="org":
            slot=space(dict(binding,subject=subject,workspace=workspace))
            prior=tx.get("workspace_scope",slot)
            if prior:
                previous=digest([tx.org,subject,workspace,domain,binding["epoch"],prior["stamp"]])[:32]
                if fresh_context:
                    # A managed clean opening invalidates every ticket carrying the old stamp.
                    tx.drop("workspace_scope",slot)
        tokens=issue(tx,subject,domain,workspace)
        grant_row=tx.get("ticket",digest(tokens["model"]))
        key=digest([tx.org,subject,workspace,domain,grant_row["epoch"],grant_row["scope"]])[:32]
        until=memory_permit(binding) if domain=="org" and personal_memory else 0
        if until:
            tx.put("ticket",digest(tokens["model"]),dict(grant_row,memory_until=until))
        return dict(directory=str(directory),workspace=workspace,subject=subject,domain=domain,
                    scopeStamp=grant_row["scope"],spaceKey=key,epoch=grant_row["epoch"],
                    appearanceFrom=previous if previous and previous!=key else None,
                    memoryUntil=until,
                    captureEnabled=bool(domain=="org" and tx.get("binding",subject).get("capture",{}).get("enabled")),
                    gateway=gateway,organization=organization if domain=="org" else None,**tokens)


def renew(store,tokens,ttl=900,*,with_context=False):
    """Only a live supervisor holding every role may extend this launch before expiry."""
    check(0<ttl<=900)
    with store.tx() as tx:
        # A lease authenticates the device. Each model/tool call still checks live scope.
        from organization.governance import scope
        owner=identify(tx,tokens["model"],"model")
        fresh=owner["domain"]!="org" or bool(owner["scope"] and scope(tx,owner)==owner["scope"])
        roles=("model","mcp","panel","observer","capture") if owner["domain"]=="org" else ("model",)
        deadline=now()+ttl
        for role in roles:
            key=digest(tokens[role])
            row=tx.get("ticket",key)
            check(row and row["audience"]==role and row["expires"]>now() and all(
                row[k]==owner[k] for k in ("workspace","epoch","subject","domain","scope","launch")),"stale")
            tx.put("ticket",key,dict(row,expires=max(deadline,row["expires"])))
    return (deadline,fresh) if with_context else deadline


def allow_reference(db, key, evidence, until, model):
    with db.tx() as tx:
        return permit(tx,key,"model",evidence,until,model)


def withdraw_reference(db,key,approval,expected_digest,reason):
    """Stop this exact grant, not internal reading or a later approval."""
    with db.tx() as tx:
        old=tx.get("revoked_model",approval)
        if old:
            check(old["key"]==key and old["digest"]==expected_digest)
            return old
        row=tx.get("version",key)
        check(reason and approval and row and row.get("approval")==approval and row["digest"]==expected_digest,"stale")
        record=dict(key=key,digest=expected_digest,at=now(),reason=reason)
        tx.put("revoked_model",approval,record)
        tx.put("version",key,dict(row,approval=None))
        tx.bump("sources")
        from organization.temporal import schedule
        schedule(tx,key)
        return record


def allow_annotation(db,slot,expected,evidence,until,model):
    """Independent operator permission for one confirmed shared comment, never the private note field."""
    with db.tx() as tx:
        value=tx.get("annotations",slot)
        check(value and value["seq"]==expected and value["shared"] and value["text"] and evidence and until>now())
        row=tx.get("version",value["version"])
        check(row and row["state"]=="active" and row.get("approval") and value["chunk"] in row["chunks"])
        parent=tx.get("approval",row["approval"])
        check(parent["model"]==model and parent["expiry"]>=until)
        tx.put("annotations",slot,dict(value,basis=row["approval"],evidence=evidence,until=until,approved_model=model))


def allow_preference(org,subject,key,evidence,until):
    with org.db.read() as tx:
        binding=tx.get("binding",subject)
        items=tx.get("memory",subject)
    check(binding and binding["enabled"] and evidence and until>now())
    u=dict(binding,subject=subject)
    org.wk.verify(u)
    check(key in {m["id"] for m in memory_items(None,org.wk,u,receipts=items)})
    with org.db.tx() as tx:
        check(binding==tx.get("binding",subject) and items==tx.get("memory",subject)
              and not tx.get("memory_intent",subject) and until>now(),"stale")
        items[key].update(approved_until=until,evidence=evidence)
        tx.put("memory",subject,items)
        tx.bump("memory/"+subject)


def practice_clearance(org,key,model,until,evidence):
    """Trusted, separate consent for typed summaries. A source permit alone never suffices."""
    from organization.practice import clearance
    with org.db.tx() as tx:
        if until is None:
            tx.put("practice_permit",key,dict(blocked=True))
        else:
            clearance(tx,tx.get("version",key),model,until,evidence)
        from organization.temporal import schedule
        schedule(tx,key)


def summary_rule(org,kb,audience,model,until,evidence):
    """Separate, revocable library clearance for anonymous structured practice only."""
    check(kb and audience and model and evidence)
    key=digest([kb,audience,model])
    with org.db.tx() as tx:
        if until is None:
            tx.drop("practice_rule",key)
        else:
            check(until>now())
            tx.put("practice_rule",key,dict(id=uid(),model=model,expiry=until,evidence=evidence))


def timeline_rule(org,kb,audience,evidence,until):
    """IT grant for future typed events. Revoke covers previously generated events in this scope."""
    from organization.temporal import withdraw
    key=digest([kb,audience])
    with org.db.tx() as tx:
        if until is not None:
            check(evidence and until>now())
            tx.put("time_rule","enabled",True)
            tx.put("time_rule",key,dict(expiry=until,evidence=evidence))
        else:
            tx.drop("time_rule",key)
            for k,r in tx.many("version",tx.items("time_grant")).items():
                if (r["kb"],r["audience"])==(kb,audience):
                    withdraw(tx,k)


def reconcile_upload(org,key,doc):
    """IT supplies a native document ID after a lost acknowledgement. Never upload it again."""
    from organization.processing import Worker, inspect_version
    with org.db.read() as tx:
        prior=tx.get("version",key)
        check(prior and prior["state"] in ("uploading","reconcile") and not prior.get("doc")
              and prior.get("kind")=="experience" and Worker.authorized(tx,prior),"stale")
        payload=tx.get("staging",key)
        check(payload and digest(payload["text"].encode())==prior["original"],"source_mismatch")
    row=dict(prior,doc=doc)
    # WeKnora is authoritative. A similar title or a partial section is insufficient.
    facts=inspect_version(org.wk,row)
    check(facts and len(facts["order"])==1,"manual_reconciliation_required")
    original=org.wk.chunk("@worker",prior["kb"],doc,facts["order"][0])
    check(original["content"]==payload["text"],"source_mismatch")
    remote=org.wk.api("@worker","knowledge/"+doc)
    check(remote["title"]==row["title"],"source_mismatch")
    with org.db.tx() as tx:
        check(not tx.get("restore","hold") and tx.get("version",key)==prior and
              Worker.authorized(tx,row) and not any(r.get("doc")==doc for r in tx.items("version").values()),"stale")
        tx.put("version",key,dict(row,state="indexing",recovered_at=now(),recovered_chunks=facts["chunks"]))
    return dict(status="indexing")
