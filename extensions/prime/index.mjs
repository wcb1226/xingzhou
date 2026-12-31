// Host bridge. Scoped in-memory adaptations are in compat.mjs. No edits to npm files or DSH.
import {projectViews} from './views.mjs'
import {managedPrime,managedCollector} from './compat.mjs'
import {join, isAbsolute, basename, dirname} from 'node:path'
import {readFileSync, mkdirSync, lstatSync} from 'node:fs'
import {freemem} from 'node:os'
import {setImmediate as nextFrame} from 'node:timers/promises'
import {fileURLToPath} from 'node:url'
export const name='xz-prime'
export const inject=['llm','tools','systemPrompt','connection','webServer','settings']
const packages=fileURLToPath(new URL('../../node_modules/',import.meta.url))
const active=Symbol.for('xingzhou.prime.live')
export function localDirs(env){
  const home=env.DSH_HOME
  if(!home||!isAbsolute(home)||basename(home)!=='dsh'||!/^([a-f0-9]{32})$/.test(basename(dirname(home)))||
      env.DSH_REFERENCE_SESSION_COLLECTOR_DIR!==join(home,'prime-index'))throw Error('scope')
  const memory=join(home,'prime-memory'),index=join(home,'prime-index')
  for(const p of [dirname(home),home,index,memory]){
    mkdirSync(p,{recursive:true})
    const s=lstatSync(p)
    if(!s.isDirectory()||s.isSymbolicLink())throw Error('redirect')
  }
  for(const p of [join(index,'projection.db'),join(memory,'memory.db')]){
    try{const s=lstatSync(p);if(!s.isFile()||s.nlink!==1)throw Error('redirect')}
    catch(e){if(e.code!=='ENOENT')throw e}
  }
  return {home,index,memory}
}
function pinned(){
  for(const [pkg,v] of Object.entries({'@deepseek-ai/dsh':'0.4.0-rc.1','dsh-prime-memory':'0.37.1','dsh-reference-session-collector':'0.2.30'})){
    if(JSON.parse(readFileSync(join(packages,pkg,'package.json'),'utf8')).version!==v)throw Error('version')
  }
}
export async function apply(ctx){
  const until=Number(process.env.XZ_MEMORY_UNTIL)
  const life=new AbortController()
  const valid=()=>Number.isSafeInteger(until)&&until>Date.now()/1000&&!life.signal.aborted
  if(!valid())return
  const releases=[]
  const close=async()=>{
    life.abort()
    if(globalThis[active]===valid)delete globalThis[active]
    for(const release of releases.splice(0).reverse())try{await release()}catch{}
  }
  ctx.effect(()=>close)
  try{
    pinned()
    const {home,index,memory}=localDirs(process.env)
    if(globalThis[active])throw Error('duplicate')
    const drs=await managedCollector()
    const pm=await managedPrime()
    if(!valid()||drs.resolveIndexDir()!==index||drs.resolveDshHome()!==home)throw Error('scope')
    // 0.2.30's Web entry targets older DSH. Supply only its standalone
    // lifecycle and in-process reader, never the old browser HTTP surface.
    process.env[drs.SYNC_BUDGET_ENV]='350'
    process.env[drs.SYNC_INTERVAL_ENV]='90000'
    function effect(f){
      const off=f()
      if(typeof off==='function')releases.push(off)
      return off
    }
    drs.apply({logger:ctx.logger,effect,inject(){},get(){}})
    await nextFrame()
    if(!valid()||!drs.drsReadFacade())throw Error('index')
    const observer=setInterval(()=>{if(!valid())void close()},1000)
    observer.unref()
    releases.push(()=>clearInterval(observer))
    // One managed provider. Do not expose the native anonymous diagnostics
    // endpoint, provider settings, downloads or external key storage.
    let revision=0,retiring=0
    const project=agent=>{
      const cwd=agent?.session?.header?.cwd
      if(typeof cwd!=='string'||!isAbsolute(cwd))return
      let active
      try{active=ctx.get('workingDirectory')?.get?.(agent.session)}catch{return}
      if(active&&typeof active==='string'&&active!==cwd)return
      return cwd
    }
    const web={protocol:ctx.webServer.protocol,getOrigin:()=>ctx.webServer.getOrigin?.(),
      register(route){
        if(route.path!=='/dsh-memory/rpc')throw Error('route')
        const off=ctx.webServer.register({...route,auth:'required',async handler(req,res,...args){
          const path=new URL(req.url,'http://localhost').pathname
          if(req.headers['x-xz-panel']!=='1'||!valid()||!/^\/dsh-memory\/rpc\/(stats|list-records|records-delete|session-mode-get|session-mode-set)$/.test(path)){
            res.writeHead(403).end('{}');return
          }
          res.setHeader('X-XZ-Memory-Until',String(until))
          res.setHeader('Cache-Control','no-store')
          if(!path.endsWith('/records-delete'))return route.handler(req,res,...args)
          retiring++;revision++
          try{return await route.handler(req,res,...args)}
          finally{retiring--;revision++}
        }})
        return off
      }}
    const llm=new Proxy(ctx.llm,{get(target,key){
      if(key==='stream')return options=>{
        if(!valid()||freemem()<768*1024*1024)throw Error('memory deferred')
        return target.stream({...options,provider:'deepseek-official',model:'deepseek-flash',
          purpose:'xz-personal-memory',signal:AbortSignal.any([life.signal,...(options.signal?[options.signal]:[])])})
      }
      const value=target[key]
      return typeof value==='function'?value.bind(target):value
    }})
    const tools={register(t){
      if(!['memory_search','memory_read_scene','conversation_search'].includes(t.name))return ()=>{}
      const metadata=t.name==='memory_read_scene'?{
        description:'沿用本项目的做法时，可按场景名查有效记忆。@scenes 仅列当前项目场景名，persona 查项目偏好。旧记忆不能证明已完成或代替现行制度。',
        parameters:{...t.parameters,path:{...t.parameters.path,description:'场景名、@scenes 或 persona'}}
      }:{}
      const off=ctx.tools.register({...t,...metadata,async execute(args,exec){
        const cwd=project(exec?.agent),stamp=revision
        if(!valid()||retiring||!cwd)throw Error('本项目记忆不可用')
        const answer=await t.execute(args,exec)
        if(!valid()||stamp!==revision||project(exec.agent)!==cwd)throw Error('记忆状态已变更')
        return answer
      }})
      if(typeof off==='function')releases.push(off)
      return off
    }}
    const overrides={xzViews:projectViews(project,drs.drsReadFacade),llm,webServer:web,tools,effect,
      inject(names,fn){
        // DSH 0.4 mounts settings before this extension, but the Cordis
        // callback may arrive after Prime selected its legacy read fallback.
        if(names.length===1&&names[0]==='settings'&&typeof ctx.get('settings')?.update==='function'){
          const off=fn(scoped)
          if(typeof off==='function')releases.push(off)
          return off
        }
        return ctx.inject(names,fn)
      },
      on(event,fn,...args){
        const off=ctx.on(event,(...params)=>{
          if(event==='session/event'&&!project({session:params[0]}))return
          if(event!=='agent/pre-step')return valid()?fn(...params):undefined
          const [payload,next]=params,cwd=project(payload.agent),stamp=revision
          if(!valid()||retiring||!cwd)return next()
          let base
          return Promise.resolve(fn(payload,async()=>{base=await next();return base}))
            .then(r=>valid()&&stamp===revision&&project(payload.agent)===cwd?r:base)
        },...args)
        if(typeof off==='function')releases.push(off)
        return off
      },
      get(k){return Object.hasOwn(overrides,k)?overrides[k]:ctx.get(k)}
    }
    const scoped=new Proxy(ctx,{get(target,key){
      if(Object.hasOwn(overrides,key))return overrides[key]
      const value=target[key]
      return typeof value==='function'?value.bind(target):value
    }})
    await pm.apply(scoped,pm.Config({scope:'workspace',dataDir:memory,
      llm:{mode:'host',provider:'deepseek-official',model:'deepseek-flash'},
      live:{memoryMutate:true},embedding:{enabled:false},workspaceSource:{enabled:false},
      l2:{enabled:false},l3:{enabled:false},slots:{enabled:false,inject:false},audit:{enabled:false},
      extract:{backgroundMessages:0},recall:{strategy:'keyword',includePersona:false,includeSceneNav:false},
      trace:{captureContent:false}}))
    if(!valid())throw Error('expired')
    globalThis[active]=valid
    ctx.logger.info('星舟本机记忆已加载')
  }catch(e){
    await close()
    ctx.logger.warn('星舟本机记忆不可用，保留原工作台。'+(e.code||e.name))
  }
}
