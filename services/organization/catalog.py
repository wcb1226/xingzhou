"""Derived views for authorized queries. Cache inputs, never per-user decisions."""
from . import insight, ontology, wisdom


def active_events(tx):
    def build():
        return tuple(sorted((r["sequence"],r["key"]) for r in tx.items("outbox").values() if r["active"]))
    return tx.cached("events",tx.get("epoch","outbox",0),build)


def load(tx):
    def build():
        rows=tx.items("version")
        approvals=tx.many("approval",[r["approval"] for r in rows.values() if r.get("approval")])
        by_method,by_topic,complete={},{},set()
        # Static grant checks are a property of this version + approval generation.
        # No member/scope decision, current time or remote membership is cached.
        groups={}
        dependencies=[]
        for k,r in rows.items():
            if r["state"]!="active":
                continue
            if r.get("links"):
                dependencies.append(k)
            grant=approvals.get(r.get("approval"))
            if (grant and grant["key"]==k and grant["digest"]==r["digest"] and
                    grant["purpose"]=="model" and grant["domain"]==r["audience"]):
                group=groups.setdefault((r["kb"],r["audience"],grant["model"]),[{},r["effective"],grant["expiry"]])
                group[0][k]=r
                group[1]=max(group[1],r["effective"])
                group[2]=min(group[2],grant["expiry"])
            if wisdom.complete_practice(r):
                complete.add(k)
            by_method.setdefault(insight.method(r),[]).append(k)
            topic=r.get("conditions",{}).get("scenario")
            if topic:
                by_topic.setdefault((r["kb"],r["audience"],topic),[]).append(k)
        return rows,approvals,by_method,by_topic,frozenset(complete),ontology.index(rows),groups,dependencies
    data=tx.cached("catalog",tx.get("epoch","catalog",0),build)
    tx.by_method,tx.by_topic,tx.complete_practices,tx.term_index,tx.model_groups,tx.linked_versions=data[2:]
    return data[:2]
