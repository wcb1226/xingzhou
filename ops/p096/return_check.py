"""RC.25 IT receipt. Read locally, print only fixed field names, never activate the product."""
from pathlib import Path
import json,re,sys
VERSIONS=("weknora_image_digest","parser_version","embedding_id","embedding_dimension","restore_point")
CHECKS=("managed_environment","it_identity","network_policy","wk_membership","graph_apoc","database_recovery",
        "signed_distribution","model_clearance")

def require(condition):
    if not condition:raise ValueError("invalid")

def unique(pairs):
    obj=dict(pairs)
    require(len(obj)==len(pairs))
    return obj

def present(v):
    return type(v) is str and v.isprintable() and 0<len(v.strip())<=160

def inspect(raw):
    r=json.loads(raw,object_pairs_hook=unique)
    require(type(r) is dict and set(r)=={"build","environment","employee_release","versions","verification"})
    require(r["build"]=="0.26.0-rc.25" and r["environment"]=="synthetic-only" and r["employee_release"] is False)
    v,g=r["versions"],r["verification"]
    require(type(v) is dict and type(g) is dict and set(v)==set(VERSIONS) and set(g)==set(CHECKS))
    pending,failed=[],[]
    for k in VERSIONS:
        x=v[k]
        if x is None or x=="":
            pending.append(k)
        elif k=="embedding_dimension":
            require(type(x) is int and x>0)
        elif k=="weknora_image_digest":
            require(present(x) and re.fullmatch("sha256:[a-f0-9]{64}",x))
        else:require(present(x))
    for k in CHECKS:
        x=g[k]
        require(type(x) is dict and set(x)=={"owner_role","evidence_id","status"})
        if x["status"]=="pending":
            pending.append(k)
            continue
        require(x["status"] in ("verified","failed") and present(x["owner_role"]) and present(x["evidence_id"]))
        if x["status"]=="failed":failed.append(k)
    return dict(pending=pending,failed=failed,complete=not pending and not failed,employee_release=False)

if __name__=="__main__":
    try:
        f=Path(__file__).resolve().with_name("readiness.json")
        require(f.stat().st_size<65536)
        result=inspect(f.read_bytes())
    except (OSError,ValueError,RecursionError):
        print(json.dumps(dict(error="receipt_format",employee_release=False)))
        sys.exit(1)
    print(json.dumps(result,indent=2))
    if result["failed"]:sys.exit(2)
