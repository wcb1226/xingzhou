import {setTimeout as sleep} from 'node:timers/promises'

export function validateSite(cfg){
  const u=new URL(cfg.server)
  if(u.protocol!=='https:'||u.origin!==cfg.server||!u.hostname||u.hostname.endsWith('.invalid')||
     typeof cfg.device!=='string'||!cfg.device.trim()||cfg.device.length>128||
     (cfg.workspace!==undefined&&(typeof cfg.workspace!=='string'||!cfg.workspace.trim()))||
     (cfg.crew!==undefined&&typeof cfg.crew!=='boolean'))throw Error('site')
  return cfg
}
export function validateFeed(cfg,server){
  const u=new URL(cfg.url)
  if(u.origin!==server||u.protocol!=='https:'||u.username||u.password||u.hash||u.search||
     u.href!==server+'/desktop/win-x64/'||cfg.provider!=='generic'||cfg.updaterCacheDirName!=='xingzhou-updater'||
     typeof cfg.publisherName!=='string'||!cfg.publisherName.trim()||/[\r\n]/.test(cfg.publisherName)||
     Object.keys(cfg).some(k=>!['url','provider','publisherName','updaterCacheDirName'].includes(k)))throw Error('feed')
  return cfg
}
export async function acquire(site,release,name,password,memory=false){
  if(typeof name!=='string'||typeof password!=='string'||!name.trim()||!password)throw Error('denied')
  let lease,closed=false
  const post=async(op,body={})=>{
    const reply=await fetch(site.server+'/terminal/'+op,{method:'POST',redirect:'error',cache:'no-store',
      headers:{'content-type':'application/json',...(lease?{authorization:'Bearer '+lease}:{})},
      body:JSON.stringify(body),signal:AbortSignal.timeout(op==='logout'?5000:18000)})
    if(reply.status===409)throw Error('version')
    if(!reply.ok)throw Error([502,503,504].includes(reply.status)?'retry':reply.status===403?'denied':'server')
    return reply.json()
  }
  const data=await post('login',{release,delivery_protocol:'version-links-v1',name:name.trim(),password,device:site.device,workspace:site.workspace??'desk',domain:'org',memory:memory===true})
  password=''
  lease=data.lease
  if(typeof lease!=='string'||!lease)throw Error('invalid')
  const close=async()=>{
    if(closed)return
    closed=true
    try{await post('logout')}catch{console.warn('Xingzhou lease retirement awaiting server expiry')}
  }
  if(data.release!==release||data.delivery_protocol!=='version-links-v1'||data.ticket?.domain!=='org'){
    await close()
    throw Error('version')
  }
  const renew=async(onStale)=>{
    for(const delay of [0,2000,8000]){
      if(delay)await sleep(delay)
      if(closed)return false
      try{
        const reply=await post('renew')
        if(reply.context_stale)onStale?.()
        return reply.status==='ok'
      }
      catch(e){if(['server','denied'].includes(e.message))return false}
    }
    return false
  }
  return {ticket:data.ticket,renew,close}
}
