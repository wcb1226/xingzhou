"""Entrypoint for a managed local candidate. External access requires an in-process IT grant authority."""
import json
import os
import sys
import time
import subprocess
import threading
import socket
from contextlib import contextmanager
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"ops"),str(ROOT/"services"),str(ROOT/"platform"/"egress")]
import uvicorn
from organization.store import Store, check, digest, uid, VERSION
from organization.native import WeKnora, Neo
from organization.service import Organization
from organization.processing import Worker
from organization.api import make_app
from gateway import gateway
from control import session, bind, renew


def verify():
    release=json.loads((ROOT/"release.json").read_text())
    check(release["environment"]=="managed-candidate" and release["release_id"]==VERSION,"version_mismatch")
    for name, expected in release["files"].items():
        check(digest((ROOT/name).read_bytes())==expected,"manifest_mismatch")
    return release


def policy(origin):
    cfg=json.loads((ROOT/"platform"/"egress"/"local.json").read_text())
    check(cfg["external_requests"]==0 and cfg["environment"]=="synthetic-only")
    check(cfg["release"]==json.loads((ROOT/"release.json").read_text())["release_id"])
    return dict(cfg,origin=origin,simulation=True,credential="simulation-"+uid())


@contextmanager
def serving(app):
    sock=socket.socket()
    sock.bind(("127.0.0.1",0))
    port=sock.getsockname()[1]
    server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=port,access_log=False,
                                      log_level="error",timeout_graceful_shutdown=2))
    t=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True)
    t.start()
    try:
        for _ in range(500):
            if server.started: break
            if not t.is_alive(): raise RuntimeError("service_failed")
            time.sleep(.02)
        check(server.started,"startup_timeout")
        yield "http://127.0.0.1:"+str(port)
    finally:
        server.should_exit=True
        t.join(6)
        sock.close()


@contextmanager
def services(config):
    """The same adapters for enrollment, the background worker and the interactive host."""
    from contextlib import ExitStack
    verify()
    check(config.get("mode") in ("synthetic-only","managed-trial"))
    if config["mode"]=="managed-trial":
        check(config["org"] and config.get("issuer") and config["issuer"]!="synthetic")
    if config.get("action")=="enroll":
        check(config["binding"]["issuer"]==config.get("issuer","synthetic"))
    check(config["domain"] in ("personal","org"))
    with ExitStack() as stack:
        store=Store(config["database"],config["org"])
        stack.callback(store.engine.dispose)
        wk=graph=None
        if config["domain"]=="org":
            wk=WeKnora(config["weknora"],lambda subject:config["weknora_sessions"][subject])
            stack.callback(wk.http.close)
            for kb,caps in config.get("libraries",{}).items():
                options={"search_group","rerank_model"}
                check(all(isinstance(caps[k],str) and 0<len(caps[k])<=128 for k in options.intersection(caps)))
                check(set(caps)-options<={"vector","keywords","semantic_graph","wiki","auto_tag","summary","questions","isolated_cleanup"} and all(type(x) is bool for k,x in caps.items() if k not in options))
                wk.capabilities[kb]=caps
            if config.get("action")!="enroll":
                graph=Neo(config["bolt"],tuple(config["neo_auth"]))
                stack.callback(graph.driver.close)
        org=Organization(store,wk,graph)
        if config["domain"]=="org" and config.get("drive"):
            from organization.drive import attach
            attach(org,config["drive"])
        yield org


def retire(store,ticket):
    # Retire only this launch, not other open workspaces or the member binding.
    with store.tx() as tx:
        for role in ("model","mcp","panel","observer","capture"):
            if role in ticket:
                tx.drop("ticket",digest(ticket[role]))


@contextmanager
def running(org,config,*,provider=None):
    from contextlib import ExitStack
    domain=config["domain"]
    with ExitStack() as stack:
        # Only an in-process supervisor may provision an alternative. Never parse credentials from the app.
        if provider is None:
            check(config.get("mode","synthetic-only")=="synthetic-only")
            cfg=policy(config["local_simulator"])
        else:
            cfg=provider.settings(org,config)
        protected=() if cfg["simulation"] else (config["database"],*config.get("weknora_sessions",{}).values(),
                                               *config.get("neo_auth",[])[1:])
        g=stack.enter_context(serving(gateway(org,cfg,protected=protected)))
        a=stack.enter_context(serving(make_app(org))) if domain=="org" else None
        ticket=session(org,config["subject"],domain,config["workspace"],Path(config["space"]).resolve(),g,a,
                       fresh_context=config.get("fresh_context") is True)
        stack.callback(retire,org.db,ticket)
        if provider is not None:
            provider.attach(org,ticket,cfg)
        # No database credentials or parent model environment goes to Node.
        env={key:os.environ[key] for key in ("SystemRoot","WINDIR","PATH","USERPROFILE","TEMP","TMP",
             "ProgramFiles","ProgramFiles(x86)","LOCALAPPDATA","ComSpec","PATHEXT","SystemDrive","ProgramData")
             if key in os.environ}
        env["XZ_RISK_PYTHON"]=sys.executable
        ticket["fileRisk"]=config.get("file_risk",{})
        child=subprocess.Popen(["node",str(ROOT/"launch.mjs")],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                               env=env,text=True,encoding="utf8",creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        try:
            child.stdin.write(json.dumps(ticket)+"\n")
            child.stdin.flush()
            line=child.stdout.readline()
            check(line,"host_not_ready")
            address=json.loads(line)["address"]
            check(address.startswith("http://127.0.0.1:"),"host_address")
            stop=threading.Event()
            def heartbeat():
                while not stop.wait(240) and child.poll() is None:
                    try:
                        renew(org.db,ticket)
                    except Exception:
                        # Never prolong a superseded, revoked or expired grant.
                        return
            thread=threading.Thread(target=heartbeat,daemon=True)
            thread.start()
            try:
                yield address
            finally:
                stop.set()
                thread.join(3)
        finally:
            child.stdin.close()
            child.wait(timeout=12)
            child.stdout.close()


def managed(config,*,provider=None):
    action=config.get("action")
    check(action in ("enroll","worker","start","provision_graph"))
    with services(config) as org:
        if action=="provision_graph":
            check(config["domain"]=="org")
            org.graph.provision()
            return
        if action=="worker":
            check(config["domain"]=="org")
            worker=Worker(org.db,org.wk,org.graph)
            stop=threading.Event()
            if config.get("graphiti"):
                from organization.temporal import worker as project_time
                threading.Thread(target=project_time,args=(org.db,config["graphiti"],stop,org.wk),daemon=True).start()
            def watch():
                sys.stdin.readline()
                stop.set()
            threading.Thread(target=watch,daemon=True).start()
            while not stop.is_set():
                worker.cycle(maintenance_seconds=5)
                stop.wait(5)
            return
        if action=="enroll":
            check(config["domain"]=="org")
            bind(org,config["subject"],config["binding"])
            return
        with running(org,config,provider=provider) as address:
            print(json.dumps(dict(address=address)),flush=True)
            sys.stdin.readline()


if __name__=="__main__":
    config=json.loads(sys.stdin.readline())
    check(config.get("mode")=="synthetic-only")
    managed(config)
