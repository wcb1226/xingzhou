"""Accounting in 10^-8 CNY. All mutations share the authority transaction with usage."""
import re
from .store import check, digest, uid, now

UNIT=100_000_000
TAG=re.compile("[a-f0-9]{64}")


def money(n):
    check(type(n) is int and 0<n<=100000*UNIT,"amount")
    return n


def account(tx,s):
    return tx.get("wallet",s,dict(lots={},frozen={},log=[]))


def save(tx,s,w,action,reference,**details):
    check(all(v["left"]>=0 for v in w["lots"].values()),"balance")
    i=uid()
    tx.put("wallet_entry",i,dict(subject=s,action=action,ref=reference,at=now(),**details))
    w["log"].append(i)
    tx.put("wallet",s,w)


def allocate(tx,s,kind,n,ref,until=0):
    check(kind in ("company","reward","personal") and ref and tx.get("binding",s))
    w=account(tx,s)
    key=digest([kind,ref])
    if key in w["lots"]:
        item=w["lots"][key]
        check(item["amount"]==n and item["expiry"]==until,"conflict")
        return key
    check((kind=="personal" and until==0) or (kind!="personal" and until>now()))
    w["lots"][key]=dict(kind=kind,ref=ref,expiry=until,amount=money(n),left=n)
    save(tx,s,w,"credit",ref,amount=n,kind=kind)
    return key


def order(tx,s,n):
    check(tx.get("finance","mode")=="simulation" and tx.get("binding",s)["enabled"])
    key=uid()
    tx.put("purchase",key,dict(subject=s,currency="CNY",amount=money(n),state="pending",until=now()+900))
    return key


def callback(tx,key,s,currency,n,state):
    # Local simulator only. No member endpoint accepts payment notifications.
    item=tx.get("purchase",key)
    check(tx.get("finance","mode")=="simulation" and item and state in ("paid","failed","cancelled"))
    check((s,currency,money(n))==(item["subject"],item["currency"],item["amount"]),"conflict")
    if item["state"]!="pending":
        check(state==item["state"],"conflict")
        return state
    if item["until"]<=now():
        state="expired"
    if state=="paid":
        check(tx.get("binding",s)["enabled"])
        allocate(tx,s,"personal",n,key)
    tx.put("purchase",key,dict(item,state=state,at=now()))
    return state


def refund(tx,s,key,n,ref,*,admin=False,success=True):
    w=account(tx,s)
    item=w["lots"].get(digest(["personal",key]))
    check(tx.get("finance","mode")=="simulation" and item and (admin or tx.get("binding",s)["enabled"]))
    data=dict(subject=s,order=key,amount=money(n),success=success)
    if tx.get("refund",ref):
        check(tx.get("refund",ref)==data,"conflict")
        return
    check(item["left"]>=n,"balance")
    if success:
        item["left"]-=n
    tx.put("refund",ref,data)
    save(tx,s,w,"refund" if success else "refund_failed",ref,order=key,amount=n)


def channel(u,sid):
    check(isinstance(sid,str) and TAG.fullmatch(sid))
    return digest([u["subject"],u["epoch"],u["workspace"],u["scope"],u.get("launch"),sid])


def consent(tx,u,sid,n,rate):
    check(tx.get("finance","mode")=="simulation" and rate and rate==tx.get("finance","rate"),"tariff")
    check(not tx.get("consent",channel(u,sid),{}).get("task"),"conflict")
    tx.put("consent",channel(u,sid),dict(id=uid(),cap=money(n),left=n,rate=rate,expires=now()+900))


def stop(tx,u,sid,task=None):
    key=channel(u,sid)
    active=tx.get("consent",key,{})
    if not task or active.get("task") in (None,task):
        tx.drop("consent",key)


def current(w):
    return sorted((k for k,v in w["lots"].items() if not v["expiry"] or v["expiry"]>now()),
                  key=lambda k:(w["lots"][k]["expiry"] or 10**14,k))


def reserve(tx,u,rid,estimate,sid,task,rate):
    s=u["subject"]
    if not tx.get("finance","enabled"):
        return
    check(tx.get("finance","rate")==rate,"tariff")
    key=channel(u,sid) if sid and task and TAG.fullmatch(task) else ""
    a=tx.get("consent",key,{})
    if tx.get("finance","mode")=="simulation" and a and a["expires"]>now() and a["rate"]==rate and a.get("task",task)==task:
        a["task"]=task
    else:
        a={}
    w=account(tx,s)
    remaining=money(estimate)
    chunk={}
    for k in current(w):
        item=w["lots"][k]
        personal=item["kind"]=="personal"
        n=min(remaining,item["left"],a.get("left",0) if personal else remaining)
        if n:
            chunk[k]=n
            item["left"]-=n
            remaining-=n
            if personal:
                a["left"]-=n
    check(not remaining,"member_balance")
    if a:
        tx.put("consent",key,a)
    w["frozen"][rid]=dict(parts=chunk,key=key,consent=a.get("id"))
    save(tx,s,w,"reserve",rid,parts=chunk,amount=estimate)


def settle(tx,s,rid,amount):
    w=account(tx,s)
    hold=w["frozen"].pop(rid,None)
    if not hold:
        return
    check(type(amount) is int and amount>=0)
    used={}
    lines={}
    a=tx.get("consent",hold["key"],{})
    # Preserve original order after JSON roundtrip. Never charge past the hold.
    for k,n in sorted(hold["parts"].items(),key=lambda kv:(w["lots"][kv[0]]["expiry"] or 10**14,kv[0])):
        item=w["lots"][k]
        charged=min(n,amount)
        used[k]=charged
        lines[item["kind"]]=lines.get(item["kind"],0)+charged
        amount-=charged
        item["left"]+=n-charged
        if item["kind"]=="personal" and a and a["id"]==hold["consent"]:
            a["left"]+=n-charged
            tx.put("consent",hold["key"],a)
    if amount:
        tx.put("finance_review",rid,dict(amount=amount,subject=s,state="organization"))
    save(tx,s,w,"settled",rid,parts=used,charges=lines,organization=amount,amount=sum(used.values()))


def reconcile(tx,rid,amount,receipt):
    row=tx.get("usage",rid)
    check(row and receipt and type(amount) is int and 0<=amount<=row["amount"])
    if row["status"]=="reconciled":
        check(row["receipt"]==receipt and row["amount"]==amount,"conflict")
        return
    check(row["status"] in ("reconcile","rate_limited"))
    # One supplier receipt cannot close two distinct disputed transactions.
    marker=digest(["billing-receipt",receipt])
    check(tx.get("billing_receipt",marker) in (None,rid),"conflict")
    check(not any(k!=rid and r.get("status")=="reconciled" and r.get("receipt")==receipt
                  for k,r in tx.items("usage").items()),"conflict")
    tx.put("billing_receipt",marker,rid)
    settle(tx,row["subject"],rid,amount)
    tx.put("usage",rid,dict(row,status="reconciled",receipt=receipt,amount=amount))


def statement(tx,u,sid):
    s=u["subject"]
    w=account(tx,s)
    available=dict(company=0,reward=0,personal=0)
    orders=[]
    for k in current(w):
        line=w["lots"][k]
        available[line["kind"]]+=line["left"]
        if line["kind"]=="personal" and line["left"]:
            orders.append(dict(id=line["ref"],left=line["left"]))
    logs=tx.many("wallet_entry",w["log"][-40:])
    a=tx.get("consent",channel(u,sid),{})
    return dict(available=available,orders=orders,enabled=bool(tx.get("finance","enabled")),
                simulation=tx.get("finance","mode")=="simulation",rate=tx.get("finance","rate"),
                approved=a.get("left",0) if a.get("expires",0)>now() else 0,
                pending=sum(sum(x["parts"].values()) for x in w["frozen"].values()),
                lines=[{k:v for k,v in logs[i].items() if k in ("at","action","amount","charges","kind","organization")}
                       for i in reversed(w["log"][-40:])])


def action(tx,u,a):
    s=u["subject"]
    op=a["action"]
    sid=a["session"]
    n=a.get("amount")
    if op=="request":
        tx.put("supplement",uid(),dict(subject=s,at=now(),state="requested"))
    elif op=="authorize":
        consent(tx,u,sid,n,a["rate"])
    elif op=="cancel":
        stop(tx,u,sid)
    elif op=="purchase":
        key=order(tx,s,n)
        callback(tx,key,s,"CNY",n,"paid")
    elif op=="refund":
        refund(tx,s,a["order"],n,digest([s,a["request"]]))
    else:
        check(False)
    return dict(status="ok")
