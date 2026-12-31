"""Offline release gate, never enables live data. No credentials read."""
from pathlib import Path
import json
import sys
from hashlib import sha256

def report(root):
    meta=json.loads((root/"release.json").read_text())
    errors=[]
    for name,expected in meta["files"].items():
        leaf=root/name
        if not leaf.is_file() or sha256(leaf.read_bytes()).hexdigest()!=expected:
            errors.append(name)
    required=["weknora_image_digest","parser_version","embedding_id","embedding_dimension","restore_point"]
    waiting=[name for name in required if not meta.get(name)]
    not_verified=["managed_environment","it_identity","network_policy","wk_membership","graph_apoc",
                  "database_recovery","signed_distribution","model_clearance"]
    return dict(release=meta["release_id"],integrity_errors=errors,unconfirmed=waiting,
                external_gates=not_verified,ready_for_live=False)

if __name__=="__main__":
    data=report(Path(__file__).resolve().parents[1])
    print(json.dumps(data,indent=2))
    sys.exit(1 if data["integrity_errors"] or "--live" in sys.argv else 0)
