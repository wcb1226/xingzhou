// Only these verified 0.37.1 modules, only during import in our managed process.
// Leave npm, DSH and personal installations on disk unchanged.
import {registerHooks} from 'node:module'
import {createHash} from 'node:crypto'
import {readFileSync} from 'node:fs'
const dist=new URL('../../node_modules/dsh-prime-memory/dist/',import.meta.url)
function once(code,anchor,replacement){
  if(code.split(anchor).length!==2)throw Error('prime contract')
  return code.replace(anchor,()=>replacement)
}
function protectedModules(){
  const files=new Map()
  function adapt(file,hash,convert){
    const url=new URL(file+'.js',dist)
    const source=readFileSync(url)
    if(createHash('sha256').update(source).digest('hex')!==hash)throw Error('prime integrity')
    files.set(url.href,convert(source.toString('utf8')))
  }
  // For authorization decisions an unreadable retirement list cannot mean "none".
  // Keep upstream's ordinary UI fallback intact. Only this host opts in to strict reads.
  adapt('store/sqlite','03545b4c4131adc55631f9e2a7803872112bcded86f82270f383ff60fb0c38fb',code=>{
    code=once(code,'    listL1(opts) {','    listL1(opts) { if(opts.xzRequireReadable && this.isDegraded())throw Error("unavailable");')
    const failure=code.split('    listL1(opts) {')[1].match(/catch \(err\) \{\s+this\.logger.*L1 浏览列表查询失败/u)?.[0]
    if(!failure)throw Error('prime list contract')
    return once(code,failure,failure.replace('catch (err) {','catch (err) { if(opts.xzRequireReadable)throw Error("unavailable");'))
  })
  // Offline pending sessions must recover their workspace from the persisted header.
  adapt('pipeline/runner','556a4b2b04e4367cbef8f5876b3d9c39528dbdcecaec7733584e5ffab664166a',code=>{
    code=once(code,'sessionWorkspaceIdOf(this.ctx, sessionId, { ctx: this.ctx, identity: cfg.workspaceIdentity }), anchorMap,',
      'sessionWorkspaceIdOf(this.ctx, sessionId, { ctx: this.ctx, identity: cfg.workspaceIdentity }) ?? await this.ctx.xzViews.offlineWorkspaceOf(this.ctx,sessionId), anchorMap,')
    return once(code,'            // 指数退避:压制闲置兜底/补跑在 LLM 故障期间的连环重试(成功消费时清零)',
      '            if (err instanceof Error && err.message === "missing project") {\n'+
      '                this.extractFailures.set(sessionId, { streak: 0, nextAt: Number.POSITIVE_INFINITY });\n'+
      '                await this.persistPending(opts?.noBufferCap).catch(() => { });\n'+
      '                return [];\n'+
      '            }\n'+
      '            // 指数退避:压制闲置兜底/补跑在 LLM 故障期间的连环重试(成功消费时清零)')
  })
  // Prime's workspace option normally promotes chat to global scope. No
  // implicit promotion of HR conversations, even if the model says "chat".
  adapt('pipeline/l1','201d10d2ab74d9d08b395279d268730467aa980a27b6c7036e135958d10a79ca',code=>{
    const anchor='const scopeMode = normScope(cfg.scope);'
    // L1 shares its previous scene name across sessions. Also slice(-0)
    // returns the entire history buffer. Neither may seed another extraction.
    code=once(code,'let lastScene = chainState.lastSceneName;', "let lastScene = '';")
    code=once(code,'const backgroundMsgs = background.slice(-cfg.extract.backgroundMessages);',
      'const backgroundMsgs = cfg.extract.backgroundMessages ? background.slice(-cfg.extract.backgroundMessages) : [];')
    return once(once(code,anchor,anchor+"\n    if(scopeMode!=='workspace'||!workspaceId)throw Error('missing project')"),
      '...resolveRecordScope(scopeMode, family, workspaceId),',"...resolveRecordScope(scopeMode, family, workspaceId, 'workspace'),")
  })
  // Sanitize at the logger entrance, before both native file and host sinks.
  adapt('util/filelog','a3658bdc13765bc292f9a97a48c4d266da4e12d5ce844e9a370121aed4c8a173',code=>{
    for(const level of ['info','warn','error']){
      const anchor=level+': (m) => {'
      const fixed=level==='info'?"String(m).includes('分层蒸馏记忆插件就绪')?'[memory] ready':null":"'[memory] "+level+"'"
      code=once(code,anchor,anchor+' m='+fixed+'; if(!m)return;')
    }
    return once(code,'logger.debug?.(m)','undefined')
  })
  // The upstream guide describes optional tools that cannot prove scope.
  adapt('hooks/recall','2ebb179b6482339218ca499e327d076f68a974dd6eede2b32888bf84163f18ee',code=>
    once(code,code.match(/const MEMORY_TOOLS_GUIDE = [\s\S]*?<\/memory-tools-guide>.;/u)?.[0]||'',
      "const MEMORY_TOOLS_GUIDE = 'memory_search 查当前项目记忆。memory_read_scene 按场景名或 persona 读当前有效摘要。conversation_search 在当前项目查历史原话。以当前要求为准。';"))
  adapt('tools/index','3d5a0be6ad86bde9aa07b5bb75c7684b120144fab0591e6a49c2bc8e01369b43',code=>{
    const body=code.match(/const p = args\.path\.trim\(\);[\s\S]*?return \{ content: content \?\? '' \};/u)?.[0]
    if(!body)throw Error('scene handler changed')
    code=once(code,body,'return ctx.xzViews.scene(exec,stores,args.path.trim(),familyOfCaller(exec),passesValidityGate);')
    return once(code,'drsc.search(args.query,','ctx.xzViews.history(exec,stores,args.query,')
  })
  return files
}
let loading
async function verifiedImport(){
  const files=protectedModules()
  const hook=registerHooks({load(url,context,next){
    if(!files.has(url))return next(url,context)
    const source=files.get(url)
    files.delete(url)
    return {format:'module',shortCircuit:true,source}
  }})
  try{
    const prime=await import('dsh-prime-memory')
    if(files.size)throw Error('unmanaged prime')
    return prime
  }finally{hook.deregister()}
}
export function managedPrime(){return loading??=verifiedImport()}

let collector
export function managedCollector(){
  return collector??=loadCollector()
}
async function loadCollector(){
  const target=new URL('../../dsh-reference-session-collector/lib/index.js',dist)
  const raw=readFileSync(target)
  if(createHash('sha256').update(raw).digest('hex')!=='b433ef2a07b96cda0416d3d8866812003d26a1aed58c093ad0fdbe8628e98d01')throw Error('collector integrity')
  // SQLite binds a JSON array, never interpolated session IDs.
  let source=once(raw.toString('utf8'),'WHERE segments_fts MATCH ? ${opts.session',
    'WHERE segments_fts MATCH ? ${opts.xzSessions ? "AND s.session_id IN (SELECT value FROM json_each(?))" : ""} ${opts.session')
  source=once(source,'...opts.session !== void 0 && opts.session !== "" ? [opts.session] : [],',
    '...(opts.xzSessions ? [JSON.stringify(opts.xzSessions)] : []), ...opts.session !== void 0 && opts.session !== "" ? [opts.session] : [],')
  // Use the existing in-memory index directly. Native listSessions sorts the entire
  // index on every page even when only the workspace and session ID are needed.
  source=once(source,'listSessions: (offset, limit) => listSessions(ctx, offset, limit),',
    'xzSessions: () => ctx.store.summaries.values(), listSessions: (offset, limit) => listSessions(ctx, offset, limit),')
  let loaded=false
  const hook=registerHooks({load(url,context,next){
    if(url!==target.href)return next(url,context)
    loaded=true
    return {format:'module',shortCircuit:true,source}
  }})
  try{
    const result=await import('dsh-reference-session-collector')
    if(!loaded)throw Error('unmanaged collector')
    return result
  }finally{hook.deregister()}
}
