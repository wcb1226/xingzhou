// A separate native list entry. The DSH attachment rail and send action remain unchanged.
window.__ModuleLoader__.load({id:'@xingzhou/file-risk',factory:require=>{
  const {createElement:h,useEffect,useState}=require('react')
  const action={padding:'2px 5px',borderRadius:5,border:'1px solid currentColor',fontSize:12,cursor:'pointer',color:'inherit',background:'transparent'}
  async function report(sessionId,receipts,dismiss,signal){
    const res=await fetch('/xingzhou-file-risk',{method:'POST',credentials:'same-origin',signal,
      headers:{'Content-Type':'application/json','X-XZ-File-Risk':'1'},body:JSON.stringify({sessionId,receipts,dismiss})})
    if(!res.ok)throw Error()
    return res.json()
  }
  async function saveCopy(file,spans){
    const rows=(await file.text()).split('\n')
    const ranges=new Map()
    for(const [n,start,end] of spans){
      if(!ranges.has(n))ranges.set(n,Array.from(rows[n-1]))
      ranges.get(n).fill('＊',start,end)
    }
    for(const [n,line] of ranges)rows[n-1]=line.join('')
    const blob=new Blob([rows.join('\n')],{type:'text/plain;charset=utf-8'})
    const a=document.createElement('a')
    a.href=URL.createObjectURL(blob)
    a.download='已遮盖-'+file.name
    a.click()
    setTimeout(()=>URL.revokeObjectURL(a.href),30000)
  }
  function Notice({sessionKey,conversation,input,useSession}){
    const running=useSession(s=>s.running)
    const ids=input?.attachmentIds||[]
    const [state,setState]=useState(null)
    const [message,setMessage]=useState(null)
    const [hidden,hide]=useState([])
    const uploads=conversation?.fileUploads
    function drafts(){
      const map=uploads?.getSnapshot?.()||{}
      return ids.flatMap(id=>map[id]?.status==='ready'&&map[id].file?[{id,receipt:map[id].receiptId}]:[])
    }
    useEffect(()=>{
      let timer,controller
      let until=Date.now()+1800
      const refresh=async()=>{
        clearTimeout(timer)
        controller?.abort()
        const own=controller=new AbortController()
        try{
          const data=await report(sessionKey,drafts().map(d=>d.receipt),undefined,own.signal)
          if(!own.signal.aborted){
            setState({sessionKey,...data})
            if(data.pending||running||Date.now()<until)timer=setTimeout(refresh,data.pending?400:1250)
          }
        }catch{}
      }
      const off=uploads?.subscribe?.(()=>{until=Date.now()+1800;void refresh()})
      void refresh()
      return ()=>{clearTimeout(timer);controller?.abort();if(typeof off==='function')off()}
    },[sessionKey,uploads,running,JSON.stringify(ids)])
    if(state?.sessionKey!==sessionKey)return null
    const notes=state.notes.filter(n=>!hidden.includes(sessionKey+n.id))
    if(!notes.length)return null
    return h('section',{'data-xz-risk':'notice',role:'status','aria-label':'文件风险提醒',
      style:{borderRadius:10,border:'1px solid #db9d39',borderLeftWidth:4,padding:'9px 12px',
      marginBottom:8,background:'color-mix(in srgb, #e9a23b 10%, transparent)',fontSize:13,
      lineHeight:1.6,overflowWrap:'anywhere',maxHeight:165,overflowY:'auto'}},
      ...notes.map(n=>{
        const draft=drafts().find(d=>d.receipt===n.receipt)
        const file=draft&&conversation?.resolveDraftAttachments?.([draft.id])?.[0]?.file
        return h('div',{key:n.id,style:{marginBottom:3}},
          h('div',{style:{display:'flex',alignItems:'center',gap:8}},
            h('strong',{style:{flex:1}},(n.source==='local'?'已读取文件':'附件')+' · '+n.name),
            h('button',{type:'button',style:action,onClick:()=>{
              hide(a=>a.concat(sessionKey+n.id));report(sessionKey,[],n.id).catch(()=>{})
            }},'知道了')),
          n.hits.length>0&&h('div',null,'可能包含'+n.hits.map(r=>r.label).join('、')+'。请核对分享范围，可继续工作。'),
          n.partial&&h('div',null,'未能完整检查此文件，请自行核对。'),
          n.hits.length>0&&h('details',null,h('summary',{style:{cursor:'pointer'}},'查看位置'),
            ...n.hits.map(r=>h('div',{key:r.label},r.label+' · '+r.count+' 处 · '+
              (n.source==='local'?'文件':'提取文本')+'第 '+r.lines.join('、')+' 行'+(r.count>5?' 等':''))),
            file&&n.spans&&h('button',{type:'button',style:action,
              onClick:()=>saveCopy(file,n.spans).then(()=>setMessage({sessionKey,id:n.id,text:'已遮盖匹配内容。原附件未改变，如需替换请移除并重新添加。'}),
                ()=>setMessage({sessionKey,id:n.id,text:'未能生成副本，原附件未改变。'}))},'下载遮盖副本'),
            file&&h('span',{style:{marginLeft:8}},'可用原附件卡片上的关闭按钮移除。'),
            file&&message?.sessionKey===sessionKey&&message.id===n.id&&h('div',null,message.text)))
      }))
  }
  return {inject:['slots'],apply(ctx){
    ctx.slots.inject('conversation.input.dock',()=>ctx.slots.register({
      name:'conversation.input.dock',id:'xingzhou-file-risk',order:30,
      inject:sessionId=>({sessionKey:sessionId,conversation:ctx.get('conversation')})
    },Notice))
  }}
},meta:()=>({})})
