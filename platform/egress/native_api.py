"""Managed adapters for DSH's native DeepSeek Search, Fetch and expiring image references."""
import json
import re
from datetime import datetime
from urllib.parse import urlsplit

import anyio
import httpx
from fastapi import Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from starlette.datastructures import UploadFile

from clearance import prevent_credential_echo
from organization import retrieval
from organization.store import Denied, check, digest, now, uid

FILES="/anthropic/v1/files"
TOOLS={"/v1/tools/search":"search","/v1/tools/fetch":"fetch"}
FILE_ID=re.compile(r"[A-Za-z0-9_-]{1,255}")
MIB=1024**2


async def read_limited(req,limit):
    size=int(req.headers.get("content-length",0))
    check(0<=size<=limit,"request_size")
    data=bytearray()
    async for block in req.stream():
        check(len(data)+len(block)<=limit,"request_size")
        data.extend(block)
    check(data and (not size or len(data)==size),"request_size")
    return bytes(data)


def principal(tx,u):
    # Random organization-local mapping. Never derive a public identifier from an employee number.
    key=digest([tx.org,u["issuer"],u["subject"],u["epoch"],u["domain"],u["workspace"],u["scope"]])
    owner=tx.get("ds_principal",key)
    if not owner:
        owner="xz_"+uid()
        tx.put("ds_principal",key,owner)
    return owner


def owned(tx,owner,file_id):
    check(isinstance(file_id,str) and FILE_ID.fullmatch(file_id),"file_unavailable")
    item=tx.get("ds_file",file_id)
    check(item and item["owner"]==owner and item["until"]>now(),"file_unavailable")
    return item


def model_payload(tx,u,path,body):
    owner=principal(tx,u)
    body.pop("user_id",None)
    meta=body.pop("metadata",None)
    if meta is not None:
        check(isinstance(meta,dict),"metadata")
        meta.pop("user_id",None)
    if path=="/anthropic/v1/messages":
        body["metadata"]=dict(meta or {},user_id=owner)
    else:
        body["user_id"]=owner
        if meta:body["metadata"]=meta
    # A file ID known to one member is not evidence of another member's grant.
    # Do not interpret tool JSON arguments or business fields as attachment references.
    for msg in body.get("messages",[]):
        blocks=msg.get("content")
        pending=list(blocks) if isinstance(blocks,list) else []
        while pending:
            block=pending.pop()
            if not isinstance(block,dict):continue
            if block.get("type")=="tool_result" and isinstance(block.get("content"),list):
                pending.extend(block["content"])
            for key in ("source","file","image_url","document"):
                source=block.get(key)
                if isinstance(source,dict) and ("file_id" in source or source.get("type")=="file"):
                    owned(tx,owner,source.get("file_id"))
            if "file_id" in block:owned(tx,owner,block["file_id"])
    return json.dumps(body,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()


def page(tx,owner,query):
    limit=int(query.get("limit",100))
    check(0<limit<=10000,"invalid")
    records=[item["info"] for item in tx.items("ds_file").values() if item["owner"]==owner and item["until"]>now()]
    records.sort(key=lambda r:(r["created_at"],r["id"]),reverse=True)
    after=query.get("after_id")
    if after:
        owned(tx,owner,after)
        records=records[next(i for i,r in enumerate(records) if r["id"]==after)+1:]
    data=records[:limit]
    return dict(data=data,has_more=len(records)>limit,first_id=data[0]["id"] if data else None,
                last_id=data[-1]["id"] if data else None)


async def upload_info(raw,ctype):
    # Parse the exact bytes that will be authorized. DSH supplies a single image and explicit expiry.
    from starlette.formparsers import MultiPartParser
    from starlette.datastructures import Headers
    async def parts():
        for i in range(0,len(raw),65536):
            yield raw[i:i+65536]
    parser=MultiPartParser(Headers({"content-type":ctype}),parts(),max_files=1,max_fields=2)
    form=await parser.parse()
    try:
        file=form["file"]
        ttl=int(form["expires_after[seconds]"])
        check(isinstance(file,UploadFile) and file.content_type in
              ("image/png","image/jpeg","image/gif","image/webp") and 0<file.size<=128*MIB,"file")
        check(form["expires_after[anchor]"]=="created_at" and 3600<=ttl<=2592000,"expiry")
        return dict(ttl=ttl,size=file.size,mime=file.content_type,name=file.filename)
    finally:
        await form.close()


def project_file(payload,info):
    item={k:payload[k] for k in ("id","type","created_at","mime_type","size_bytes","filename")}
    check(FILE_ID.fullmatch(item["id"]) and item["type"]=="file" and item["filename"]==info["name"]
          and item["size_bytes"]==info["size"] and item["mime_type"]==info["mime"],"file_receipt")
    at=int(datetime.fromisoformat(item["created_at"].replace('Z','+00:00')).timestamp())
    check(now()-info["ttl"]<at<=now()+300,"file_receipt")
    return item,min(at,now())+info["ttl"]


def mount_services(app,org,cfg,transport,protected,reserve,done):
    @app.post("/v1/tools/search")
    @app.post("/v1/tools/fetch")
    @app.api_route(FILES,methods=["GET","POST"])
    @app.api_route(FILES+"/{key}",methods=["GET","DELETE"])
    async def resource(req:Request):
        path,method=req.url.path,req.method
        key=req.path_params.get("key")
        token=req.headers.get("x-api-key") or req.headers.get("authorization","").removeprefix("Bearer ")
        if not token:return JSONResponse({"error":"identity"},401)
        rid=None
        code=0
        try:
            kind=TOOLS.get(path)
            info=None
            ctype=req.headers.get("content-type","")
            raw=b""
            # Authenticate before buffering a potentially large attachment. Recheck at dispatch.
            stamp=await run_in_threadpool(retrieval.model_snapshot,org,token)
            if method=="POST":
                if kind:
                    raw=await read_limited(req,2*MIB)
                    value=json.loads(raw)
                    check(isinstance(value,dict),"invalid")
                    field="query" if kind=="search" else "url"
                    check(isinstance(value.get(field),str) and value[field].strip(),"invalid")
                    if field=="url":
                        url=urlsplit(value[field])
                        check(url.scheme in ("http","https") and url.hostname and not url.username and not url.password,"url")
                    ctype="application/json"
                else:
                    check(ctype.lower().startswith("multipart/form-data;"),"file")
                    raw=await read_limited(req,129*MIB)
                    info=await upload_info(raw,ctype)
                    kind="file-upload"
                if not cfg["simulation"]:
                    secrets=(token,cfg["credential"],*protected,*cfg.get("protected",()))
                    if info:
                        check(not any(v and str(v).encode() in raw for v in secrets),"credential")
                    else:prevent_credential_echo(value,secrets)
            elif method=="DELETE":
                kind="file-delete"
            def admit():
                with org.db.tx() as tx:
                    u=retrieval.model_commit(tx,token,stamp)
                    check(u["domain"] in ("personal","org"),"domain")
                    owner=principal(tx,u)
                    if key:entry=owned(tx,owner,key)
                    if method=="GET":
                        return None,owner,entry["info"] if key else page(tx,owner,req.query_params)
                    fee=0
                    if kind in ("search","fetch") and not cfg["simulation"]:
                        fee=cfg.get("tools",{}).get(kind)
                        check(type(fee) is int and fee>0,"tariff")
                    route={"method":method,"path":path,"content_type":ctype if raw else ""}
                    return reserve(tx,u,cfg,{},path,raw,kind,fee=fee,resource=route),owner,fee
            rid,owner,amount=await run_in_threadpool(admit)
            if not rid:return JSONResponse(amount,headers={"Cache-Control":"no-store"})
            headers={"content-type":ctype} if raw else {}
            if path in TOOLS:
                headers["authorization"]="Bearer "+cfg["credential"]
            else:
                headers.update({"x-api-key":cfg["credential"],"anthropic-version":"2023-06-01",
                                "anthropic-beta":"files-api-2025-04-14"})
            async with httpx.AsyncClient(transport=transport,trust_env=False,timeout=90,follow_redirects=False) as client:
                response=await client.request(method,cfg["origin"]+path,content=raw,headers=headers)
            code=response.status_code
            if code!=200:
                if path in TOOLS and code>=400:
                    with anyio.CancelScope(shield=True):
                        await run_in_threadpool(done,rid,"not_charged",None,dict(service_amount=0,input=0,output=0,cache=0),
                                                 phase="http_response",upstream=code)
                        rid=None
                if info and code in (400,413,429) and re.search(
                        r"quota|stored files|file count|too many files",response.text[:4096],re.I):
                    return JSONResponse({"error":{"type":"quota","message":"file storage quota exceeded"}},code)
                return JSONResponse({"error":"upstream_rejected"},code if code>=400 else 502)
            data=response.json()
            if kind=="search":check(isinstance(data["results"],list),"receipt")
            elif kind=="fetch":check(isinstance(data["content"],str),"receipt")
            elif info:data,until=project_file(data,info)
            else:check(data["id"]==key and data["type"]=="file_deleted","receipt")
            if (kind=="search" and not data["results"]) or (kind=="fetch" and not data["content"].strip()):
                amount=0
            def record():
                with org.db.tx() as tx:
                    if info:
                        # Clean up expired local metadata, never enumerate the upstream account.
                        for k,entry in tx.items("ds_file").items():
                            if entry["until"]<=now():tx.drop("ds_file",k)
                        old=tx.get("ds_file",data["id"])
                        check(not old or old["owner"]==owner,"file_receipt")
                        tx.put("ds_file",data["id"],dict(info=data,owner=owner,until=until))
                    elif key:tx.drop("ds_file",key)
                done(rid,"accounted",None,dict(service_amount=amount,input=0,output=0,cache=0),
                     phase="complete",upstream=code)
            with anyio.CancelScope(shield=True):
                await run_in_threadpool(record)
                rid=None
            # Recheck the same scope before returning external content after a long operation.
            def current():
                with org.db.read() as tx:retrieval.model_commit(tx,token,stamp)
            await run_in_threadpool(current)
            return JSONResponse(data,headers={"Cache-Control":"no-store"})
        except Denied as exc:
            return JSONResponse({"error":exc.code},502 if rid else {"member_balance":402,"request_size":413,
                    "limit":429,"file_unavailable":404}.get(exc.code,403))
        except Exception:
            return JSONResponse({"error":"service_failed" if rid else "invalid_request"},502 if rid else 400)
        finally:
            if rid:
                with anyio.CancelScope(shield=True):
                    await run_in_threadpool(done,rid,"reconcile",None,{},phase="native_service",upstream=code or None)
