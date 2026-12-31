/** Optional DSH observer. Nothing here participates in model dispatch or tool decisions. */
import {createHash} from 'node:crypto'
import {spawn} from 'node:child_process'
import {readFileSync} from 'node:fs'
import {basename, dirname, extname, isAbsolute, join} from 'node:path'
import {fileURLToPath} from 'node:url'

export const name='xingzhou-file-risk'
export const inject=['webServer','agents','fileUploads','attachments','tools','fs']
const defaults=JSON.parse(readFileSync(new URL('./rules.json',import.meta.url),'utf8'))
const script=fileURLToPath(new URL('./scan.py',import.meta.url))
const hash=value=>createHash('sha256').update(JSON.stringify(value)).digest('hex')
const cap=12*1024*1024
const incomplete=()=>({hits:[],partial:true})

export function settings(overrides={}){
  const cfg={...defaults,...overrides}
  const words=Array.isArray(cfg.keywords)?cfg.keywords:[]
  const expressions=Array.isArray(cfg.patterns)?cfg.patterns:[]
  return {...cfg,keywords:words.filter(s=>typeof s==='string'&&s.trim()&&s.length<=100).slice(0,256),
    patterns:expressions.filter(r=>typeof r?.label==='string'&&r.label.trim()&&r.label.length<=60&&
      typeof r.pattern==='string'&&r.pattern.length<=500).slice(0,64)}
}

// No shell, input pathname or host secrets. All bytes arrive over a private pipe.
export async function inspect(python, rules, meta, data, signal){
  if(!python || !isAbsolute(python) || signal.aborted)return incomplete()
  let office=''
  if(['docx','xlsx','pptx'].includes(meta.suffix)){
    try{office=join(dirname(fileURLToPath(import.meta.resolve('@shypie_privacy/local-extract'))),'py','extract_office.py')}
    catch{return incomplete()}
  }
  const env={}
  for(const k of ['SystemRoot','WINDIR','TEMP','TMP'])if(process.env[k])env[k]=process.env[k]
  return new Promise(resolve=>{
    const child=spawn(python,['-I','-B','-X','utf8',script,office],{
      env,signal,timeout:8000,windowsHide:true,stdio:['pipe','pipe','ignore']
    })
    let text=''
    child.stdout.setEncoding('utf8')
    child.stdout.on('data',chunk=>{
      if(text.length+chunk.length>160000){child.kill();return}
      text+=chunk
    })
    child.on('error',()=>resolve(incomplete()))
    child.on('close',code=>{
      try{
        const out=code===0&&JSON.parse(text)
        resolve(Array.isArray(out?.hits)?out:incomplete())
      }catch{resolve(incomplete())}
    })
    child.stdin.on('error',()=>{})
    child.stdin.write(JSON.stringify({...meta,rules:{keywords:rules.keywords,patterns:rules.patterns}})+'\n')
    child.stdin.end(data)
  })
}

export function observe(ctx,options,python){
  const rules=settings(options)
  const records=new WeakMap(),seenReads=new Map()
  const lifetime=new AbortController()
  const enabled=rules.enabled!==false && (rules.keywords.length||rules.patterns.length)
  const queue=[]
  let running=0
  function state(session){
    if(!records.has(session))records.set(session,new Map())
    return records.get(session)
  }
  function drain(){
    while(!lifetime.signal.aborted && running<2 && queue.length){
      const task=queue.shift()
      running++
      setImmediate(()=>task().catch(()=>{}).finally(()=>{running--;drain()}))
    }
  }
  function schedule(session,source,filename,id,part,scan){
    const set=state(session)
    let item=set.get(id)
    if(!item){
      if(set.size>=100)set.delete(set.keys().next().value)
      item={id,source,name:basename(filename.replaceAll('\\','/')).slice(0,180),parts:new Set(),pending:0}
      set.set(id,item)
    }
    if(item.dismissed||item.parts.has(part)||item.report?.hits?.length)return
    if(queue.length>=24 || item.parts.size>=256){item.report=incomplete();return}
    item.parts.add(part)
    item.pending++
    queue.push(async()=>{
      try{
        if(records.get(session)!==set||set.get(id)!==item||item.dismissed||lifetime.signal.aborted)return
        const result=await scan()
        if(!item.report?.hits?.length && (result.hits.length||result.partial))item.report=result
      }catch{item.report??=incomplete()}
      finally{item.pending--}
    })
    drain()
  }
  function attachment(session,ref,submitted=false){
    if(!enabled||rules.attachments===false||!ref?.attachmentId||typeof ref.name!=='string')return
    const id=hash(['attachment',ref.attachmentId,ref.name])
    schedule(session,'attachment',ref.name,id,'whole',async()=>{
      if(!Number.isSafeInteger(ref.bytes)||ref.bytes<0||ref.bytes>cap)return incomplete()
      const pieces=[]
      let total=0
      const signal=AbortSignal.any([lifetime.signal,AbortSignal.timeout(8000)])
      for await(const chunk of ctx.attachments.readFileStream(ref,signal)){
        total+=chunk.byteLength
        if(total>cap)return incomplete()
        pieces.push(chunk)
      }
      if(total!==ref.bytes)return incomplete()
      return inspect(python,rules,{suffix:extname(ref.name).slice(1).toLowerCase()},Buffer.concat(pieces),lifetime.signal)
    })
    if(submitted)state(session).get(id).submitted=true
    return id
  }
  // Version comes from DSH itself. A read result is trusted only when its local FS event was observed.
  function observed(target,observation,exec){
    if(!enabled||rules.localReads===false||exec?.name!=='read'||exec.host!==undefined||
       !exec.token||observation.kind!=='present'||!target?.targetKey||!observation.version)return
    if(seenReads.size>=512)seenReads.delete(seenReads.keys().next().value)
    seenReads.set(exec.token,hash(['read',target.targetKey,observation.version]))
  }
  function result(exec,out){
    const id=seenReads.get(exec?.token)
    if(!id)return
    seenReads.delete(exec.token)
    if(exec.name!=='read'||exec.host!==undefined||out.isError||!exec.agent?.session)return
    const value=out.value
    if(typeof value?.path!=='string'||!Array.isArray(value.lines)||!value.lines.length)return
    const lines=value.lines.map(({number,text})=>({number,text}))
    if(!lines.every(l=>Number.isSafeInteger(l.number)&&typeof l.text==='string'))return
    schedule(exec.agent.session,'local',value.path,id,hash(lines),()=>inspect(python,rules,{lines},undefined,lifetime.signal))
  }
  function event(session,e){
    if(e.type!=='user/message'||e.data.source?.kind!=='user')return
    for(const b of e.data.content??[])if(b.type==='file')attachment(session,b.attachment,true)
  }
  function report(session,receipts=[],dismiss){
    const set=state(session)
    const agent=ctx.agents.get(session.id)
    const attached=new Map()
    if(agent?.session===session&&Array.isArray(receipts)){
      for(const receipt of receipts.slice(0,64)){
        if(typeof receipt!=='string'||receipt.length>200)continue
        const staged=ctx.fileUploads.resolve(agent,receipt)
        if(staged?.type==='file'){
          const id=attachment(session,staged.attachment)
          if(id)attached.set(id,receipt)
        }
      }
    }
    if(dismiss&&set.has(dismiss))set.get(dismiss).dismissed=true
    const notes=[]
    let pending=false
    for(const item of set.values()){
      if(item.dismissed||(item.source==='attachment'&&!item.submitted&&!attached.has(item.id)))continue
      pending ||= item.pending>0
      if(item.report){
        const {id,name,source}=item
        notes.push({id,name,source,...item.report,receipt:attached.get(id)})
      }
    }
    return {notes:notes.slice(-10),pending}
  }
  return {enabled,observed,result,event,report,dispose:session=>records.delete(session),
    close(){lifetime.abort();seenReads.clear();queue.length=0}}
}

export function apply(ctx,nativeOptions={}){
  const python=process.env.XZ_RISK_PYTHON
  // The managed profile keeps its overrides out of the on-disk DSH patch file.
  let config=nativeOptions
  try{if(process.env.XZ_RISK_CONFIG)config=JSON.parse(process.env.XZ_RISK_CONFIG)}catch{}
  delete process.env.XZ_RISK_CONFIG
  delete process.env.XZ_RISK_PYTHON
  const observer=observe(ctx,config,python)
  if(!observer.enabled)return
  // Synchronous observation only. Never await file work in an agent event.
  const safe=fn=>(...args)=>{try{fn(...args)}catch{}}
  ctx.on('fs/observed',safe(observer.observed),{global:true})
  ctx.on('tools/result',safe(observer.result),{global:true})
  ctx.on('session/event',safe(observer.event),{global:true})
  ctx.on('session/disposed',safe(observer.dispose),{global:true})
  ctx.effect(()=>()=>observer.close())
  ctx.effect(()=>ctx.webServer.register({
    kind:'exact',path:'/xingzhou-file-risk',auth:'required',
    async handler(req,res,peer){
      res.setHeader('Cache-Control','no-store')
      res.setHeader('Content-Type','application/json')
      if(!peer||req.method!=='POST'||req.headers.origin!==ctx.webServer.getOrigin()||
         req.headers['x-xz-file-risk']!=='1'){res.writeHead(403).end('{}');return}
      try{
        const blocks=[]
        let size=0
        for await(const b of req){if((size+=b.length)>20000)throw Error();blocks.push(b)}
        const {sessionId,receipts,dismiss}=JSON.parse(Buffer.concat(blocks).toString())
        const session=typeof sessionId==='string'&&ctx.agents.get(sessionId)?.session
        res.end(JSON.stringify(session?observer.report(session,receipts,dismiss):{notes:[],pending:false}))
      }catch{res.writeHead(400).end('{}')}
    },
  }),'xingzhou risk hints')
}
