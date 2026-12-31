"""Member and native account bindings. No HR experience or query dependencies."""
from .store import check, now, digest


def audience_ok(member,audience):
    if audience not in member["audiences"] or audience in member.get("deny",[]):
        return False
    deadlines = member.get("audience_until", {})
    return audience not in deadlines or deadlines[audience] > now()


def matching_library(tx,author,audience,kb):
    # Internal enrollment is an additional check. IT must verify native membership too.
    return (kb in author["libraries"] and audience_ok(author,audience) and
            all(x["issuer"]==author["issuer"] and x["wk_org"]==author["wk_org"] and audience_ok(x,audience)
                for x in tx.items("binding").values() if x["enabled"] and kb in x["libraries"]))


def grant(tx, subject, employee, enabled=True):
    # Only the trusted enrollment process can bind an issuer/subject to a WK identity.
    check(subject and employee.get("issuer") and employee.get("wk") and employee.get("tenant"))
    previous = tx.get("binding", subject)
    if previous:
        check(all(previous[k] == employee[k] for k in ("issuer", "tenant", "wk")))
    for key, row in tx.items("binding").items():
        check(key == subject or (row["tenant"], row["wk"]) != (employee["tenant"], employee["wk"]))
    tx.put("binding", subject, dict(employee, enabled=enabled, epoch=tx.bump("person/"+subject)))


def identify(tx, token, audience):
    t = tx.get("ticket", digest(token))
    check(t and t["audience"] == audience and t["expires"] > now())
    b = tx.get("binding", t["subject"])
    check(b and b["enabled"] and b["epoch"] == t["epoch"])
    check(t.get("credentials")==tx.get("epoch","credentials/"+t["subject"],0))
    check(not tx.get("restore","hold"),"pending_recovery")
    return dict(b, **t)
