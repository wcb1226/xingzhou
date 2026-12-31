"""Managed service behind the organization's HTTPS ingress. No component keys go to workstations."""
import threading
from contextlib import asynccontextmanager
import runtime
import control
from fastapi import FastAPI,Request
from fastapi.responses import JSONResponse
from fastapi.concurrency import run_in_threadpool
from organization import accounts,temporal,operations
from organization.store import check,Denied,digest,now,uid


def application(org,config,provider=None):
    check(config["domain"]=="org" and config["org"]==org.db.org)
    if provider is None:
        check(config["mode"]=="synthetic-only")
        model=runtime.policy(config["local_simulator"])
    else:
        model=provider.managed_settings(org,config)
    protected=[config["database"],*config["weknora_sessions"].values(),*config["neo_auth"][1:]]
    model_app=runtime.gateway(org,model,protected=protected)
    organization=runtime.make_app(org)
    running={}
    lock=threading.RLock()
    stop=threading.Event()
    activity=operations.Activity(["catalog","leases"]+(["drive"] if getattr(org,"drive",None) else [])+(["timeline"] if config.get("graphiti") else []))
    def expire():
        with lock:
            for k,(ticket,deadline) in list(running.items()):
                if deadline<=now():
                    runtime.retire(org.db,ticket)
                    del running[k]
    def maintain(name,callback):
        import logging
        try:
            while not stop.wait(5):
                activity.record(name,"running")
                try:
                    result=callback()
                    activity.record(name,"delayed" if result is False else "ok")
                except Exception:
                    activity.record(name,"failed")
                    logging.getLogger("xingzhou").error("%s_pending",name)
        finally:
            activity.record(name,"stopped")
    @asynccontextmanager
    async def life(_):
        async with model_app.router.lifespan_context(model_app),organization.router.lifespan_context(organization):
            worker=runtime.Worker(org.db,org.wk,org.graph)
            def refresh():
                return worker.cycle(maintenance_seconds=5)
            threads=[threading.Thread(target=maintain,args=(name,fn),daemon=True)
                     for name,fn in (("catalog",refresh),("leases",expire))]
            if getattr(org,"drive",None):
                from organization.drive import collect
                threads.append(threading.Thread(target=maintain,args=("drive",lambda:collect(org)),daemon=True))
            if config.get("graphiti"):
                threads.append(threading.Thread(target=temporal.worker,args=(org.db,config["graphiti"],stop,org.wk,activity),daemon=True))
            for thread in threads:
                thread.start()
            try:
                yield
            finally:
                stop.set()
                for thread in threads:
                    await run_in_threadpool(thread.join,10)
                    if thread.is_alive():
                        import logging
                        logging.getLogger("xingzhou").error("worker_stop_pending")
                with lock:
                    for ticket,_ in running.values():
                        runtime.retire(org.db,ticket)
                    running.clear()

    app=FastAPI(lifespan=life,openapi_url=None,docs_url=None,redoc_url=None)
    def metrics():
        result=activity.snapshot()
        if getattr(org,"drive",None):
            with org.db.read() as tx:
                result["drive"].update(operations.drive_health(tx,org.drive))
        return result
    app.state.operations=metrics
    def login(data):
        release=runtime.verify()["release_id"]
        if data.get("release")!=release or data.get("delivery_protocol")!="version-links-v1":
            raise Denied("version")
        name,epoch,rev=accounts.authenticate(org.db,data["name"],data["password"],data["device"])
        check(data.get("domain","org") in ("org","personal"))
        t=control.session(org,name,data.get("domain","org"),data["workspace"],"","","",personal_memory=data.get("memory") is True)
        try:
            check(t["epoch"]==epoch)
            with org.db.read() as tx:
                check(tx.get("account",name)["revision"]==rev)
            handle=uid()
            with lock:
                running[digest(handle)]=(t,now()+900)
            return dict(ticket=t,lease=handle,release=release,delivery_protocol="version-links-v1")
        except Exception:
            runtime.retire(org.db,t)
            raise

    def update(op,key):
        with lock:
            value=running.get(key)
            if op=="logout":
                if value:
                    runtime.retire(org.db,value[0])
                    del running[key]
            else:
                check(value and value[1]>now())
                deadline,fresh=control.renew(org.db,value[0],with_context=True)
                running[key]=(value[0],deadline)
                return dict(status="ok",context_stale=not fresh)
            return dict(status="ok")

    @app.post("/terminal/{op}")
    async def terminal(op:str,request:Request):
        try:
            check(op in ("login","renew","logout") and not request.headers.get("origin"))
            if op=="login":
                check(0<int(request.headers.get("content-length","0"))<=4096)
                result=await run_in_threadpool(login,await request.json())
            else:
                from organization.api import bearer
                result=await run_in_threadpool(update,op,digest(bearer(request.headers)))
            return JSONResponse(result,headers={"cache-control":"no-store"})
        except (Denied,KeyError,TypeError,ValueError) as exc:
            if isinstance(exc,Denied) and exc.code=="version":
                return JSONResponse(dict(status="version"),status_code=409)
            return JSONResponse(dict(status="access_denied"),status_code=403)
        except Exception:
            return JSONResponse(dict(status="unavailable"),status_code=503)
    @app.exception_handler(Exception)
    async def internal(req,exc):
        return JSONResponse(dict(status="unavailable"),status_code=503)

    async def dispatch(scope,receive,send):
        path=scope["path"]
        service=model_app if (path in ("/anthropic/v1/messages","/v1/chat/completions",
            "/v1/tools/search","/v1/tools/fetch","/anthropic/v1/files") or path.startswith("/anthropic/v1/files/")) else organization
        await service(scope,receive,send)
    app.mount("/",dispatch)
    return app


def serve(config,provider):
    # Ingress owns TLS, device admission and client address throttling. Never expose this port.
    with runtime.services(config) as org:
        app=application(org,config,provider)
        if config.get("register_metrics"):
            config["register_metrics"](app.state.operations)
        runtime.uvicorn.run(app,host="127.0.0.1",port=config["port"],access_log=False)
