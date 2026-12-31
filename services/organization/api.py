"""One FastAPI process, separate native MCP and human audiences."""
import logging
from time import monotonic
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.concurrency import run_in_threadpool
from mcp.server.fastmcp import FastMCP, Context
from . import capture
from .store import Denied, check, VERSION
from .membership import identify


def bearer(headers):
    value = headers.get("authorization","")
    check(value.startswith("Bearer "))
    return value[7:]


def compact_result(op,result):
    """Trim duplicate representations only at the model-facing MCP boundary."""
    if result.get("status")!="ok":
        return result
    out=dict(result)
    if op=="changes":
        out["items"]=[{k:v for k,v in item.items() if k!="resource"} for item in out["items"]]
    # A branch is a statistics partition, never an opening handle. Keep its
    # fields but remove opaque database identifiers from the compact projection.
    def clean(obj):
        if isinstance(obj,dict):
            return {k:clean(v) for k,v in obj.items() if k not in ("分支","concept")}
        if isinstance(obj,list):
            return [clean(v) for v in obj]
        return obj
    if op in ("search","impact"):
        key="items" if op=="search" else "candidates"
        def brief(item):
            # Keep the conditions, cautions, evidence level, exceptions and original link.
            omitted={"resource","method","channels"}
            if item.get("sections_count")==1:
                omitted.update(("sections_count","matched_sections","section"))
            if item.get("family")==dict(reports=1,distinct_descriptions=1,variants=1,check_exception=False):
                omitted.add("family")
            return {k:v for k,v in item.items() if k not in omitted and v not in (None,"",[],{})}
        out[key]=[brief(i) for i in out.get(key,[])]
        if op=="search" and out.get("term_leads"):
            # Two ways to the same section need one reference and one copy of results.
            main={i["source_key"]:i for i in out[key] if "source_key" in i}
            leads=[]
            for lead in out["term_leads"]:
                same=main.get(lead.get("source_key"))
                if same and same.get("practice")==lead.get("practice"):
                    lead=dict(lead,ref=same["ref"])
                    lead.pop("practice",None)
                leads.append(lead)
            out["term_leads"]=leads
        if "routes" in out:
            out.pop("paths",None)
        if op=="search" and out.get("other_scenarios") and not out.get("title_check") and not out.get("availability"):
            out["guidance"]="同批线索可用 ref 直接看原文，仅在与问题有关时采用。"
    elif op=="open":
        out.pop("sources",None)
        if len(out.get("sections",[]))==1:
            out.pop("sections")
        # The full original already contains the experience's structured fields.
        if out.get("conditions") and all(str(v) in out["text"] for k,v in out["conditions"].items()
                                        if k!="evidence_level"):
            out["evidence_level"]=out["conditions"].get("evidence_level")
            out.pop("conditions")
    return clean(out)


def evidence_result(name,result,full=False):
    """Describe the scope of this observation, including outages, in both projections."""
    out=dict(result) if full else dict(compact_result(name,result))
    status=out.get("status")
    scope=out.get("scope")
    if scope in ("no_visible_material","no_visible_kind"):
        out["coverage"]="scope" if scope=="no_visible_material" else "kind"
        out["guidance"]="当前可查范围没有"+("该类" if scope=="no_visible_kind" else "")+"材料。搜索与目录共用权限，换词不能扩大范围。只说明可核部分与缺口。"
    elif status=="unavailable" or out.get("availability") in ("partial","unavailable"):
        partial=status=="ok" and out.get("availability")=="partial"
        out["coverage"]="partial" if partial else "unavailable"
        out["guidance"]=("已有命中仍可核对，部分检索失败。" if partial else "本次服务异常，不能推断资料不存在。")+(
            "同义改词不能修复故障。目录只查标题，已有 ref 可直接看原文。缺失项标待核，先交付其余内容。"
            if name=="search" else "沿用能核实的证据，说明缺口并交付可做部分。")
    elif name=="changes" and status=="ok":
        out["coverage"]="titles_only"
    elif name=="search" and status=="empty":
        out["coverage"]="page_without_match"
        out.setdefault("guidance","本页未命中。可沿不同业务叫法、对象或来源继续查证。没有新线索时说明缺口，交付已知部分。")
    elif status=="pending_review":
        out["coverage"]="projection_pending"
        out["guidance"]="关系尚未同步，不能据此断言没有依据。已有候选可按来源核对。"
    return out


def make_app(org):
    sdk = FastMCP("xingzhou", stateless_http=True, json_response=True, streamable_http_path="/mcp",
                  log_level="ERROR", instructions="按需查明现行制度，打开原文再引用。经验只供参考，私稿不代表已分享。")

    # This SDK calls synchronous tools directly on its event loop. Keep
    # blocking SQL and WeKnora I/O on the existing ASGI worker pool.
    def invoke(ctx, name, *, full=False, **kwargs):
        started=monotonic()
        diagnostic={}
        try:
            result=org.invoke(bearer(ctx.request_context.request.headers),name,kwargs)
        except Denied as exc:
            result={"status":exc.code}
            if exc.code=="unsupported" and name=="distill":
                result["guidance"]="未生成私稿。已有材料不足以核对做法与结果时直接完成用户任务，无需补写经验。"
            if name in ("open","impact"):
                from .retrieval import ref_shape
                diagnostic=dict(stage=exc.stage,shape=ref_shape(kwargs.get("ref")))
                if exc.code=="forbidden":
                    result["guidance"]="未取得原文，不能据此推断原因。只可照录当前结果中 R_ 开头的 ref。统计分组、来源编号和引用标记都不是 ref。已有原文可沿用，否则按需从受权结果取新入口。"
                elif exc.code=="stale":
                    result["guidance"]="来源或授权已变化，需从现行授权结果重新确认。"
                elif exc.code=="empty":
                    result["guidance"]="该节不可用，请检查原文返回的 sections。"

        except Exception:
            result={"status":"unavailable","guidance":"组织查询暂不可用，区分已核实与待核内容，先完成可做部分。"}
        # Aggregate only. Never log the question, reference, answer or member.
        if isinstance(result,dict):
            logging.getLogger("xingzhou.cooperation").debug("mcp",extra={"operation":name,**diagnostic,
                "outcome":result.get("status","ok"),"duration_ms":round((monotonic()-started)*1000),
                "count":len(result.get("items") or result.get("candidates") or [])})
        if name in ("search","open","impact","changes"):
            return evidence_result(name,result,full)
        return result

    @sdk.tool()
    async def knowledge_search(query:str, ctx:Context, kind:str="", entity:str="", page:int=1, full:bool=False,
                         match_count:int=30, page_size:int=30, link_page:int=1, overview:bool=False) -> dict:
        """按业务对象查制度、做法或反例。query 写对象和动作，entity 加团队或项目专名以并查标题和关联。kind 可选 policy、experience、document。searched_kinds 指本次可查类型，区分无范围、未命中和暂不可用。主结果按检索次序，term_leads 为原文叫法。associations 经场景、同法、关系或依据延伸，via 为起点，按 link_page 单独翻页，more_links 提示后页。method_families 合看共同做法，分支不能混算。overview=true 浏览轻量目录，默认比较条件与反馈。method_candidate 可按 team-practice 借鉴，原文重新核权。用 ref 查原文。page、page_size 和 match_count 可调，more、more_terms 标记后页。full 取完整字段。"""
        return await run_in_threadpool(invoke,ctx,"search",query=query,kind=kind,entity=entity,page=page,full=full,
                      match_count=match_count,page_size=page_size,link_page=link_page,overview=overview)

    @sdk.tool()
    async def knowledge_open(ref:str, ctx:Context, section:str="", full:bool=False, known_on:str="") -> dict:
        """仅照录本次检索、关联或目录返回的 R_ 开头 ref。不要传 source_key、分支、citation 或自行拼接。返回原文、版本、证据用途及可披露的实践汇总。method_card 为只读方法候选，按条件借鉴。复盘可用 known_on（YYYY-MM-DD）筛当日已知的时间记录，此时不混入今天的反馈和补充。原件仍是现行版本。history_available 表示可查变化，timeline 中 valid 是业务起点，known 为当时获知，published 仅指系统发布，correction 为补正，缺项未知。source_key 相同表示同一版同一节。full 可取完整元数据。引用时原样附上返回的 [XZ-…]。可按 sections 深读。"""
        return await run_in_threadpool(invoke,ctx,"open",ref=ref,section=section,full=full,known_on=known_on)

    @sdk.tool()
    async def knowledge_impact(ref:str, ctx:Context, transfer_page:int=1, full:bool=False, contrast_size:int=10, route_page:int=1, contrast_page:int|None=None) -> dict:
        """追查原始依据或反例。contrasts 是同场景或同类型同名对象的不同来源，不保证同义。synthesis 是共同做法和分支的证据入口，按证据核对差异。routes 显示实际依赖，transfers 是其他场景用过同一做法的线索，可按 transfer_page 翻页。more_routes 表示有下一页依赖路径，用 route_page 续查，超过三跳可从可见节点继续。对照可独立指定 contrast_page。用返回的 ref 查原文。full 可取完整元数据。"""
        return await run_in_threadpool(invoke,ctx,"impact",route_page=route_page,contrast_page=contrast_page,ref=ref,transfer_page=transfer_page,contrast_size=contrast_size,full=full)

    @sdk.tool()
    async def knowledge_changes(ctx:Context, topic:str="", since:int=0, known_on:str="") -> dict:
        """仅核发布变化或确定专名的标题。与搜索共用权限，换词查目录不能恢复故障或证明不存在。topic 用最短明确专名，首次 since=0 即在整个可见目录中过滤子串。问当时已知时可选填 known_on（YYYY-MM-DD），仅过滤时间线，标题和原件仍为当前获准版本。省略 topic 是列出全库，请勿为查某件事写循环逐页扫描。需要变更清单时可以翻页，more 只表示还有更新记录。有 ref 可查原文。无结果不能推断已撤回或未授权。按语义查现行资料用 knowledge_search。"""
        return await run_in_threadpool(invoke,ctx,"changes",topic=topic,since=since,known_on=known_on)

    @sdk.tool()
    async def knowledge_distill(title:str, scenario:str, method:str, limit:str, ctx:Context,
                          observed_result:str="", evidence_level:str="proposal", applies_to:str="",
                          exceptions:str="", aliases:str="", relations:str="", based_on_refs:list[str]|None=None,
                          interpretation:str="", suggestion:str="", report_quote:str="") -> dict:
        """relations 可选，仅从明确材料提取，如 部门|某部|申请|岗位|某岗 或 培训班|某班|涉及|席位|某名额。关系用分号分隔，不从经验推断正式审批或人员事实。aliases 可填材料中确有的业务别称和常见问法，用分号分隔，不写人名或个人标识。仅为本人实践起草私稿。reported 需在 report_quote 提供本人原话，method 和 observed_result 分别逐字摘取已做、实测两段，保留失败与否定，不含写作要求。主观判断填 interpretation，改进填 suggestion，未试过不能写成已做。没有依据时仅可作 proposal。based_on_refs 只填实际依赖且已打开的依据。分享由本人决定。"""
        return await run_in_threadpool(invoke,ctx,"distill",interpretation=interpretation,suggestion=suggestion,report_quote=report_quote,title=title,scenario=scenario,method=method,limit=limit,
                      observed_result=observed_result,evidence_level=evidence_level,applies_to=applies_to,
                      exceptions=exceptions,aliases=aliases,relations=relations,based_on_refs=based_on_refs or [])

    @sdk.tool()
    async def memory_suggest(kind:str, text:str, ctx:Context, currentQuote:str="", earlierQuote:str="", replaces:str="") -> dict:
        """提议个人长期偏好 preference 或项目约定 project，保留必要的本人原话，临时要求不保存。等待本人核对。"""
        return await run_in_threadpool(invoke,ctx,"suggest",kind=kind,text=text,currentQuote=currentQuote,earlierQuote=earlierQuote,replaces=replaces)

    @sdk.tool()
    async def knowledge_feedback(ref:str, note:str, ctx:Context) -> dict:
        """仅起草对已查看经验的反馈建议，不能代表本人评价。"""
        return await run_in_threadpool(invoke,ctx,"feedback",ref=ref,note=note)

    @sdk.tool()
    async def knowledge_assess(ref:str, other:str, comparison:str, ctx:Context) -> dict:
        """暂存两份可见资料的差异和适用条件，不能改变原文或发布状态。"""
        return await run_in_threadpool(invoke,ctx,"assess",ref=ref,other=other,comparison=comparison)

    @asynccontextmanager
    async def life(app):
        async with sdk.session_manager.run():
            yield

    app = FastAPI(lifespan=life, version=VERSION, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def boundary(request, next_handler):
        try:
            role = {"/mcp":"mcp", "/xz/observe":"observer"}.get(request.url.path, "panel")
            if request.url.path.startswith("/xz/capture/"):
                role="capture"
            token = bearer(request.headers)
            def authorized():
                with org.db.read() as tx:
                    identify(tx,token,role)
            await run_in_threadpool(authorized)
            return await next_handler(request)
        except Denied as e:
            return JSONResponse({"status":e.code},status_code=403)

    @app.post("/xz/capture/{op}")
    async def capture_job(op:str,request:Request):
        try:
            check(int(request.headers.get("content-length","0")) in range(1,24577))
            return await run_in_threadpool(capture.dispatch,org,bearer(request.headers),op,await request.json())
        except Denied as e:
            return JSONResponse({"status":e.code},status_code=403)
        except (TypeError,ValueError,KeyError,AttributeError):
            return JSONResponse({"status":"invalid"},status_code=400)

    @app.post("/xz/observe")
    async def observe(request:Request):
        try:
            check(int(request.headers.get("content-length","0")) in range(1,65537))
            return await run_in_threadpool(org.observe, bearer(request.headers), await request.json())
        except (Denied,TypeError,ValueError,KeyError):
            return JSONResponse({"status":"unverified"},status_code=403)

    @app.api_route("/xz/v1/{path:path}", methods=["GET","POST"])
    async def member(path:str, request:Request):
        try:
            if request.method == "POST":
                check(int(request.headers.get("content-length","0")) in range(1,12_000_001))
                a = await request.json()
            else:
                a = dict(request.query_params)
                if "after" in a:
                    a["after"]=int(a["after"])
                check(path in ("me/panel","me/context","changes") or path.endswith(("/read","/compare","/sources")))
            check(isinstance(a,dict))
            return await run_in_threadpool(org.host, bearer(request.headers),path,a)
        except Denied as e:
            return JSONResponse({"status":e.code},status_code=409 if e.code in ("stale","conflict") else 403)
        except (TypeError, ValueError, KeyError):
            return JSONResponse({"status":"bad_request"},status_code=400)
        except Exception:
            return JSONResponse({"status":"unavailable"},status_code=503)

    app.mount("/",sdk.streamable_http_app())
    return app
