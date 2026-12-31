"""Messages passthrough. A local protocol double or IT-supplied compliant upstream only."""
import codecs
from contextlib import asynccontextmanager
import logging
from clearance import Refused, prevent_credential_echo, require_grant
import json
from time import monotonic
from urllib.parse import urlsplit

import anyio
import httpx
# Pinned by services/requirements.in. Reuse SSE framing, never reserialize the bytes sent to DSH.
from httpx_sse._decoders import SSEDecoder, SSELineDecoder
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.concurrency import run_in_threadpool

from organization.store import now, digest, check, Denied, uid


from native_api import model_payload, mount_services, read_limited


class Usage:
    """Observe protocol receipts independently of the consumer and HTTP connection lifetime."""

    def __init__(self, streaming, chat, observer=None):
        self.streaming, self.chat = streaming, chat
        self.buffer = bytearray()
        self.usage = {}
        self.started = self.final_output = self.end = False
        self.reason = None
        self.decode = codecs.getincrementaldecoder("utf-8-sig")()
        self.lines, self.events = SSELineDecoder(), SSEDecoder()
        self.frame_size = 0
        self.observer = observer

    def feed(self, block):
        if not self.streaming:
            self.buffer.extend(block)
            if len(self.buffer) > 8_388_608:
                raise ValueError()
            return
        self.frame_size += len(block)
        if self.frame_size > 8_388_608:
            raise ValueError()
        for line in self.lines.decode(self.decode.decode(block)):
            event = self.events.decode(line)
            if not line:
                self.frame_size = 0
            if not event or not event.data:
                continue
            if self.chat and event.data.strip() == "[DONE]":
                self.end = True
                break
            obj = event.json()
            if not isinstance(obj,dict) or obj.get("error") or obj.get("type") == "error":
                raise ValueError()
            if self.chat:
                self.read_chat(obj)
                continue
            kind = obj.get("type")
            if not kind or event.event not in ("message",kind):
                raise ValueError()
            if self.observer and kind=="content_block_delta" and obj.get("delta",{}).get("type")=="text_delta":
                self.observer.feed(obj["delta"]["text"].encode())
            if kind == "message_start":
                if self.started:
                    raise ValueError()
                self.started = True
                self.update(obj["message"]["usage"])
            elif kind == "message_delta":
                if not self.started:
                    raise ValueError()
                self.reason = obj["delta"].get("stop_reason") or self.reason
                delta = obj.get("usage",{})
                self.update(delta)
                self.final_output |= "output_tokens" in delta
            elif kind == "message_stop":
                self.end = True
                break

    def update(self, counts):
        if not isinstance(counts,dict):
            raise ValueError()
        for name in ("input_tokens","output_tokens","cache_read_input_tokens","cache_creation_input_tokens",
                     "prompt_tokens","completion_tokens","prompt_cache_hit_tokens"):
            if name in counts:
                value=counts[name]
                if type(value) is not int or value < 0 or value > 2**53-1:
                    raise ValueError()
                self.usage[name]=value

    def read_chat(self,obj):
        if obj.get("usage") is not None:
            self.update(obj["usage"])
        if obj.get("choices"):
            self.reason=obj["choices"][0].get("finish_reason") or self.reason

    def facts(self):
        if not self.streaming:
            obj=json.loads(self.buffer)
            if not isinstance(obj,dict) or obj.get("error"):
                return {}
            if self.chat:
                self.read_chat(obj)
            else:
                self.update(obj.get("usage",{}))
                self.reason=obj.get("stop_reason")
            self.end=True
        elif not self.chat and not (self.started and self.reason and self.final_output):
            # message_start.output_tokens is provisional. Never bill it as a final receipt.
            return {}
        u=self.usage
        inp,out = (("prompt_tokens","completion_tokens") if self.chat else ("input_tokens","output_tokens"))
        if not self.end or inp not in u or out not in u:
            return {}
        cache = u.get("prompt_cache_hit_tokens" if self.chat else "cache_read_input_tokens",0)
        created=0 if self.chat else u.get("cache_creation_input_tokens",0)
        total=u[inp] if self.chat else u[inp]+cache+created
        if cache>total:
            return {}
        return dict(input=total,output=u[out],cache=cache,cache_created=created,reason=self.reason if self.reason in
                    ("stop","end_turn","tool_use","max_tokens","length","tool_calls","stop_sequence","refusal") else "other")


def delivery_stage(connection,phase,fault,*,native=False):
    """A missing counter never establishes that the provider received nothing."""
    if phase=="complete":
        return "final_receipt"
    if phase=="response_body":
        return "stream_incomplete"
    if phase=="http_response":
        return "http_rejection"
    if connection.get("body_started"):
        return "body_in_flight"
    if connection.get("headers_started"):
        return "headers_in_flight"
    if (native and phase=="before_headers" and fault in ("ConnectError","ConnectTimeout")
            and connection.get("attempts",0)>0 and connection.get("headers_started")==0
            and connection.get("body_started")==0):
        return "connect_only"
    return "uncertain"


def reserve(tx, u, cfg, body, path, raw, label, sid="", task="", *, fee=None, resource=None):
    chat = path == "/v1/chat/completions"
    check((u["domain"]=="processing")==chat and u["model"]==cfg["model"])
    if fee is None:
        check(body["model"]==cfg["model"])
    if not cfg["simulation"]:
        if cfg.get("authorize"):
            if resource:
                cfg["authorize"](tx,u,raw,label,resource=resource)
            else:
                cfg["authorize"](tx,u,raw,label)
        require_grant(tx,u,cfg,raw,label,resource)
        if cfg.get("authorize"):
            tx.drop("clearance",digest(raw))
    price = cfg["pricing"]
    risk = fee if fee is not None else cfg["context"]*price["input"]+body.get("max_tokens",cfg["max_output"])*price["output"]
    check(0 < body.get("max_tokens",cfg["max_output"]) <= cfg["max_output"],"limit")
    rows = list(tx.items("usage").values())
    own = [r for r in rows if r["subject"]==u["subject"]]
    # Purpose is diagnostic, not an authority or a way to bypass a pending replay.
    fingerprint=digest([path,body]) if resource is None else digest([resource,digest(raw)])
    check(not any(r["status"] in ("reconcile","reserved","rate_limited") and r.get("fingerprint",fingerprint)==fingerprint
                  for r in own),"reconcile")
    for limit,subset in [(cfg["all"],rows),(cfg["member"],own)]:
        ceiling=limit["requests"]
        allowed=(cfg["simulation"] and risk==0) if ceiling is None else len(subset)<ceiling
        amount_ok=limit["amount"] is not None and sum(r["amount"] for r in subset)+risk<=limit["amount"]
        check(allowed and amount_ok
              and sum(r["status"]=="reserved" for r in subset)<limit["parallel"],"limit")
    request_id=uid()
    if fee and u["domain"]=="org":
        from organization.wallet import reserve as member_reserve
        member_reserve(tx,u,request_id,fee,"","",price)
    if label=="conversation" and risk and sid and task and u["domain"]=="org":
        from organization.wallet import reserve as member_reserve
        # Forecast for the member only. Do not change model limits or the global risk reserve.
        forecast=min(risk,((len(raw)+2)//3)*price["input"]+min(body.get("max_tokens",1024),1024)*price["output"])
        member_reserve(tx,u,request_id,forecast,sid,task,price)
    tx.put("usage",request_id,dict(subject=u["subject"],model=u["model"],purpose=u["domain"],
            call_kind=label,fingerprint=fingerprint,wire=digest(raw),at=now(),status="reserved",request_id=request_id,
            amount=risk,tariff=price["version"]))
    return request_id


class _Borrowed(httpx.AsyncBaseTransport):
    """Only share TCP/TLS transport. Request cookies, auth and client state stay private."""
    def __init__(self,owner):
        self.owner=owner
    async def handle_async_request(self,request):
        return await self.owner.handle_async_request(request)
    async def aclose(self):
        pass  # Owned by this gateway's lifespan, never the request.


def gateway(org, cfg, transport=None, *, protected=()):
    target = urlsplit(cfg["origin"])
    if cfg["simulation"]:
        check(target.scheme=="http" and target.hostname=="127.0.0.1" and target.port)
    else:
        check(target.scheme=="https" and target.hostname in cfg["it_hosts"] and cfg["credential"])
    check(not target.username and not target.query and not target.fragment and not target.path)
    # runtime.running owns one app per host. Only successfully authorized tickets
    # enter the pool. In-process protocol doubles without lifespan stay one-shot.
    wires={}
    live=False
    @asynccontextmanager
    async def lifetime(app):
        nonlocal live
        live=True
        try:
            yield
        finally:
            live=False
            with anyio.CancelScope(shield=True):
                async with anyio.create_task_group() as group:
                    for owner in wires.values():
                        group.start_soon(owner.aclose)
            wires.clear()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None,lifespan=lifetime)
    origin=cfg["origin"]

    def done(rid, status, latency, facts, *, phase, upstream=None, fault=None, observer=None, connection=None):
        with org.db.tx() as tx:
            row = tx.get("usage",rid)
            if row["status"]!="reserved":
                return
            if facts:
                p=cfg["pricing"]
                row["amount"]=facts["service_amount"] if "service_amount" in facts else (facts["input"]-facts["cache"])*p["input"]+facts["cache"]*p["cache"]+facts["output"]*p["output"]
            if status=="not_submitted" or (status == "rate_limited" and cfg["simulation"]):
                row["amount"]=0
            tx.put("usage", rid,dict(row, status=status, first_ms=latency, phase=phase,
                                     upstream_status=upstream, fault=fault, finished=now(), connection=connection, **facts))
            if facts or status=="not_submitted" or (status=="rate_limited" and cfg["simulation"]):
                from organization.wallet import settle
                settle(tx,row["subject"],rid,row["amount"])
            if observer and facts:
                observer.settle(tx,rid)

    mount_services(app,org,cfg,transport,protected,reserve,done)

    @app.post("/anthropic/v1/messages")
    @app.post("/v1/chat/completions")
    async def handle(req:Request):
        try:
            check(cfg["origin"]==origin,"stale")
            # The native adapter may fall back to 20 MiB of inline image data.
            raw=await read_limited(req, 40*1024**2)
            body=json.loads(raw)
            token=req.headers.get("x-api-key") or req.headers.get("authorization","").removeprefix("Bearer ")
            path=req.url.path
            label=req.headers.get("x-deepseek-harness-xingzhou-purpose")
            # The official server-side search adapter issues its own nonstreaming Messages call.
            if not label and path=="/anthropic/v1/messages" and any(
                    t.get("type")=="web_search_20250305" for t in body.get("tools",[])):
                label="auxiliary"
            if not token:
                raise Refused("missing_ticket", "identity")
            def start():
                if not cfg["simulation"]:
                    prevent_credential_echo(body, (token, cfg["credential"], *protected, *cfg.get("protected",())))
                outbound=None
                def commit(tx,user,kind):
                    nonlocal outbound
                    outbound=model_payload(tx,user,path,body)
                    return reserve(tx,user,cfg,body,path,outbound,kind,
                        req.headers.get("x-deepseek-harness-xingzhou-session",""),
                        req.headers.get("x-deepseek-harness-xingzhou-task",""))
                result=org.begin_request(token,path,label,body,raw,cfg["simulation"],commit)
                return *result,outbound
            rid,observer,raw = await run_in_threadpool(start)
        except (KeyError,TypeError,ValueError,AttributeError):
            return JSONResponse({"error":"invalid_request"},status_code=400)
        except Refused as e:
            # No URL, payload, user, rule input or exception text in diagnostics.
            logging.getLogger("xingzhou.egress").warning("request declined %s", e.reason)
            return JSONResponse({"error":e.code},status_code=403)
        except Denied as e:
            if e.code=="member_balance":
                return JSONResponse({"error":{"type":"member_balance","message":"公司可用额度不足或仍在预留。可以在组织智慧申请补额，或稍后继续。"}},status_code=402)
            if e.code=="request_size":
                return JSONResponse({"error":e.code},status_code=413)
            if e.code=="file_unavailable":
                # Native Files adapter replaces stale references from local image bytes.
                return JSONResponse({"error":{"type":"invalid_request_error","message":"file not found"}},status_code=400)
            return JSONResponse({"error":e.code},status_code=429 if e.code=="limit" else 403)
        except Exception:
            return JSONResponse({"error":"unavailable"},status_code=503)
        headers={k:v for k,v in req.headers.items() if k in ("content-type","anthropic-version","anthropic-beta","accept")}
        chat = path=="/v1/chat/completions"
        headers["authorization" if chat else "x-api-key"]=("Bearer " if chat else "")+cfg["credential"]
        # Delegate only TCP/TLS establishment to HTTPX. Never repeat a POST
        # after any write, read failure, disconnect or upstream status.
        wire=transport
        if wire is None:
            def new_wire():
                return httpx.AsyncHTTPTransport(retries=1 if not cfg["simulation"] else 0,trust_env=False,
                    limits=httpx.Limits(keepalive_expiry=30))
            if live:
                key=digest([token,origin,cfg["credential"]])
                if key not in wires:
                    wires[key]=new_wire()
                wire=_Borrowed(wires[key])
            else:
                wire=new_wire()
        client=httpx.AsyncClient(transport=wire,timeout=httpx.Timeout(75,connect=8),trust_env=False,follow_redirects=False)
        connection=dict(attempts=0,headers_started=0,body_started=0)
        async def trace(name,info):
            if name=="connection.connect_tcp.started":
                connection["attempts"]+=1
            elif name.endswith(".send_request_headers.started"):
                connection["headers_started"]+=1
                connection["to_headers_ms"]=round((monotonic()-start_time)*1000)
            elif name.endswith(".send_request_body.started"):
                connection["body_started"]+=1
            elif name.endswith(".send_request_body.complete"):
                connection["body_sent_ms"]=round((monotonic()-start_time)*1000)
            elif name.endswith(".receive_response_headers.complete"):
                connection["response_headers_ms"]=round((monotonic()-start_time)*1000)
        start_time=monotonic()
        response=None
        latency=None
        settled=False

        async def settle(facts,phase,fault=None,code=None):
            nonlocal settled
            if settled:
                return
            status="accounted" if facts else ("rate_limited" if code==429 else "reconcile")
            # The ledger write survives cancellation, independently of socket cleanup.
            with anyio.CancelScope(shield=True):
                if observer and facts:
                    facts["result_digest"]=observer.hexdigest()
                stage=delivery_stage(connection,phase,fault,native=transport is None)
                connection["delivery"]=stage
                if stage=="connect_only" and not facts:
                    status="not_submitted"
                connection["elapsed_ms"]=round((monotonic()-start_time)*1000)
                await run_in_threadpool(done,rid,status,latency,facts,phase=phase,upstream=code,fault=fault,observer=observer,connection=dict(connection))
                settled=True

        async def close():
            with anyio.move_on_after(3,shield=True):
                try:
                    if response is not None:
                        await response.aclose()
                finally:
                    await client.aclose()

        async def watch_disconnect(scope):
            # The body is already consumed. StreamingResponse takes over after headers arrive.
            while True:
                if (await req.receive())["type"]=="http.disconnect":
                    scope.cancel()
                    return

        try:
            error=None
            async with anyio.create_task_group() as waiting:
                waiting.start_soon(watch_disconnect,waiting.cancel_scope)
                try:
                    request=client.build_request("POST",cfg["origin"]+path,headers=headers,content=raw)
                    request.extensions["trace"]=trace
                    response=await client.send(request,stream=True)
                except Exception as exc:
                    error=exc
                finally:
                    waiting.cancel_scope.cancel()
            if error is not None:
                raise error
        except BaseException as exc:
            fault=type(exc).__name__ if isinstance(exc,httpx.HTTPError) else (
                "client_failure" if isinstance(exc,Exception) else "cancelled")
            try:
                await settle({},"before_headers",fault)
            finally:
                await close()
            if not isinstance(exc,Exception):
                raise
            return JSONResponse({"error":"upstream_unavailable"},status_code=502)
        if response is None:
            try:
                await settle({},"before_headers","downstream_disconnect")
            finally:
                await close()
            return JSONResponse({"error":"cancelled"},status_code=499)
        if response.status_code!=200:
            code=response.status_code
            try:
                await settle({},"http_response",code=code)
            finally:
                await close()
            return JSONResponse({"error":"upstream_rejected"},status_code=code if code>=400 else 502)

        usage=Usage(body.get("stream",False),chat,observer)
        fault=None

        chunks=response.aiter_bytes()
        async def finish_receipt():
            # Only after a terminal delta with actual usage. Never resume generation,
            # resubmit a POST or deliver another byte after downstream cancellation.
            if (settled or fault not in (None,"downstream_disconnect") or chat or
                    not usage.streaming or not usage.reason or not usage.final_output or usage.end):
                return
            with anyio.move_on_after(.35,shield=True):
                try:
                    async for block in chunks:
                        usage.feed(block)
                        if usage.end:
                            facts=usage.facts()
                            if facts:
                                connection["receipt_after_close"]=True
                                await settle(facts,"complete",fault,200)
                            break
                except (httpx.HTTPError,ValueError,RuntimeError,KeyError,TypeError,AttributeError,IndexError,RecursionError):
                    pass

        async def forward():
            nonlocal latency,fault
            try:
                async for chunk in chunks:
                    if latency is None:
                        latency=round((monotonic()-start_time)*1000)
                    if not fault:
                        try:
                            usage.feed(chunk)
                        except (ValueError,KeyError,TypeError,AttributeError,IndexError,RecursionError):
                            # An unreadable receipt must not swallow the provider's error event.
                            fault="invalid_receipt"
                    if usage.end:
                        facts=usage.facts() if not fault else {}
                        await settle(facts,"complete" if facts else "response_body",
                                     None if facts else (fault or "missing_usage_or_end"),200)
                    yield chunk
                    if usage.end:
                        # A terminal SSE event can arrive just before the HTTP end marker.
                        # Finish that read so HTTPX can return the socket to its pool.
                        # Never wait for an unbounded tail or deliver bytes after the end.
                        if isinstance(wire,_Borrowed):
                            with anyio.move_on_after(.2):
                                await anext(chunks,None)
                        return
                try:
                    facts=usage.facts() if not fault else {}
                except (ValueError,KeyError,TypeError,AttributeError,IndexError,RecursionError):
                    facts,fault={},"invalid_receipt"
                await settle(facts,"complete" if facts else "response_body",
                             None if facts else (fault or "missing_usage_or_end"),200)
            except httpx.HTTPError as exc:
                fault=type(exc).__name__

        class Relay(StreamingResponse):
            # The generator may never be resumed after yield. Own cleanup at the ASGI boundary.
            async def listen_for_disconnect(self,receive):
                nonlocal fault
                await super().listen_for_disconnect(receive)
                fault=fault or "downstream_disconnect"

            async def __call__(self,scope,receive,send):
                try:
                    await super().__call__(scope,receive,send)
                finally:
                    try:
                        try:
                            await finish_receipt()
                        finally:
                            await settle({},"response_body",fault or "interrupted",200)
                    finally:
                        await close()

        return Relay(forward(),media_type=response.headers.get("content-type","application/json"))
    return app
