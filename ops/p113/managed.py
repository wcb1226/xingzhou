"""RC.4 supervised adapter. No public API, key store, test override, or employee release.
Import from a clean host process. The trusted site supplies secrets and approval decisions.
"""
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

from delivery import require, verify_copy


def _internal(url, https):
    target = urlsplit(url)
    require(target.hostname and not target.username and not target.password and
            not target.query and not target.fragment, "origin")
    if target.scheme == https:
        return
    local = target.hostname in ("localhost","127.0.0.1","127.0.0.2","::1")
    require(local and target.scheme == ("http" if https=="https" else "bolt"), "internal_transport")


def check_config(config):
    require(config["mode"]=="managed-trial" and config["domain"]=="org"
            and config["issuer"] and config["issuer"]!="synthetic" and config["org"],"identity")
    require(not set(config).intersection({"action","local_simulator","synthetic"}),"mode")
    require(type(config["port"]) is int and 0 < config["port"] < 65536,"port")
    require(config["database"] and config["credential"] and config["libraries"],"services")
    _internal(config["weknora"],"https")
    _internal(config["bolt"],"bolt+s")
    sessions=config["weknora_sessions"]
    require("@worker" in sessions and sessions["@worker"] and len(sessions)>1,"worker")
    require(all(sessions.values()) and len(set(sessions.values()))==len(sessions),"separate_sessions")
    require(len(config["neo_auth"])==2 and all(config["neo_auth"]),"graph")
    if config.get("graphiti"):
        graph=config["graphiti"]
        require("embed" not in graph and len(graph["neo_auth"])==2 and all(graph["neo_auth"]),"time")
        _internal(graph["bolt"],"bolt+s")
        e=graph["embedding"]
        require(e["model"] and e["key"] and e["key"] != config["credential"] and
                type(e["dimension"]) is int and e["dimension"]>0,"embedding")
        url=urlsplit(e["url"])
        require(url.hostname in ("localhost","127.0.0.1","127.0.0.2","::1"),"local_embedding")
        _internal(e["url"],"https")
    budget=config["model_budget"]
    require(budget["until"]>time.time() and budget["pricing"]["version"],"budget")
    require(set(budget)=={"total","member","until","pricing"},"budget_fields")
    for field, keys in (("pricing",("input","cache","output")),("total",("amount","requests","parallel")),
                        ("member",("amount","requests","parallel"))):
        require(all(type(budget[field][k]) is int and budget[field][k]>0 for k in keys),"tariff")
    return True


def connect_authority(config, decide):
    """Translate a trusted site's exact-body verdict into the existing Flash callback.
    The site's decision must refer to this same request, actor, scope, time and destination.
    """
    require(callable(decide),"policy")
    def authorized(grant, payload):
        if grant.get("issuer")!=config["issuer"] or grant.get("organization")!=config["org"]:
            return False
        expected=dict(grant)
        try:
            verdict=decide(dict(expected),payload)
            return (isinstance(verdict,dict) and verdict.get("allowed") is True
                    and verdict.get("request")==expected and time.time()<expected["expires"])
        except Exception:
            return False
    return authorized


def serve(kit, root, config, decide, permit_start):
    """The corporate supervisor confirms installation, policies and runtime admission.
    Neither a filled form nor a verification digest grants permission to serve.
    """
    root=Path(root).resolve(strict=True)
    proof=verify_copy(kit,"server",root)
    check_config(config)
    authority=connect_authority(config,decide)
    require(permit_start(dict(proof),config["org"],config["issuer"]) is True,"site_admission")
    # Do not accept an injected module or reuse a different installation in this interpreter.
    require(sys.flags.isolated and not any(k in sys.modules for k in
            ("it","runtime","control","central","organization","provider","gateway")),"fresh_host")
    sys.path.insert(0,str(root/"ops"))
    import it
    require(Path(it.__file__).resolve()==root/"ops"/"it.py","server_origin")
    it.serve(config,authority)
