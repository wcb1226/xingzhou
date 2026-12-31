import {readColdSessionLog} from '@deepseek-ai/dsh-session-query'
export const name='xingzhou-crew'
export const inject=['webServer','sessionPersistence']

// Intentionally exclude hidden messages, attachments, tool arguments, reasoning,
// data from prompt extensions and local paths from the envelope. The person
// still reviews and can redact paths or names occurring in their own prose.
export function transcript(events) {
  const rows=[]
  for (const e of events){
    const human=e.type==='user/message'&&e.data.source?.kind==='user'
    const message=human?e.data:e.type==='assistant/message'?e.data.message:null
    if(!message?.id||!Array.isArray(message.content))continue
    const text=message.content.filter(b=>b.type==='text'&&typeof b.text==='string').map(b=>b.text).join('\n').trim()
    if(text)rows.push({id:message.id,role:human?'我':'智能体',text})
  }
  return rows
}
export function apply(ctx){
  ctx.effect(()=>ctx.webServer.register({
    kind:'exact',path:'/xz-transcript',auth:'required',
    async handler(req,res,peer){
      res.setHeader('Cache-Control','no-store')
      res.setHeader('Content-Type','application/json')
      if(peer?.principal.kind!=='owner'||req.method!=='POST'||req.headers.origin!==ctx.webServer.getOrigin()
         ||req.headers['x-xz-panel']!=='1'||!(Number(req.headers['content-length'])<=512)){
        res.writeHead(403).end('{}');return
      }
      try{
        let buf=''
        for await(const chunk of req){buf+=chunk;if(buf.length>512)throw Error()}
        const {sessionId}=JSON.parse(buf)
        if(!/^[\w-]{1,128}$/.test(sessionId)||typeof sessionId!=='string')throw Error()
        const saved=await readColdSessionLog(ctx.sessionPersistence,sessionId,AbortSignal.timeout(12000))
        if(!saved)throw Error()
        res.writeHead(200).end(JSON.stringify({rows:transcript(saved.events)}))
      }catch{res.writeHead(404).end('{}')}
    }
  }),'crew: private transcript selection')
}
