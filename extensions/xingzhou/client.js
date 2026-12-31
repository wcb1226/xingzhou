// The client package is consumed by the pinned official DSH Web module loader.
window.__ModuleLoader__.load({id:'@xingzhou/organization',factory: require=>{
  const {createElement:h,useState,useEffect}=require('react')
  const id='@xingzhou/organization'
  const title=()=> '组织智慧'
  async function request(path,body) {
    const response=window.__XZ_POST__?new Response(...await window.__XZ_POST__('/xingzhou-panel',JSON.stringify({path,body}))):await fetch('/xingzhou-panel',{method:'POST',credentials:'same-origin',
      headers:{'Content-Type':'application/json','X-XZ-Panel':'1'},body:JSON.stringify({path,body})})
    if(!response.ok){
      const reason=(await response.json().catch(()=>({}))).status
      if(reason==='empty')throw Error('本次回答暂无可核对的组织引用。')
      if(reason==='redact')throw Error('检测到可能的个人或敏感字段，请先脱敏。')
      if(reason==='conflict')throw Error('版本或评价已改变，请刷新后核对。')
      throw Error(response.status===503?'组织服务暂时不可用，请核对当前处理状态。':'授权或来源已变化，请重新连接。')
    }
    return response.json()
  }
  const button=(text,fn)=>h('button',{type:'button',onClick:fn,style:{
    border:'1px solid color-mix(in srgb,currentColor 19%,transparent)',borderRadius:8,padding:'5px 11px',
    background:'color-mix(in srgb,currentColor 3%,transparent)',color:'inherit',font:'inherit',fontSize:13,
    margin:'4px 6px 4px 0',cursor:'pointer'
  }},text)
  const card=(key,heading,body,...actions)=>h('article',{key,style:{
    padding:'14px 0',borderBottom:'1px solid color-mix(in srgb, currentColor 18%, transparent)'
  }},h('strong',null,heading),h('div',{style:{whiteSpace:'pre-wrap',marginTop:6}},body),...actions)
  const fieldStyle={boxSizing:'border-box',display:'block',width:'100%',padding:8,borderRadius:8,
    border:'1px solid color-mix(in srgb, currentColor 25%, transparent)',font:'inherit',color:'inherit',
    background:'transparent',margin:'3px 0 9px'}
  const row={display:'flex',gap:6,alignItems:'center',flexWrap:'wrap'}
  const fields={title:'经验标题',scenario:'场景',method:'具体做法',limit:'限制与不适用情形',
    interpretation:'当事人判断（主观）',suggestion:'改进建议（未验证）',applies_to:'适用对象',exceptions:'例外',observed_result:'实际观察到的结果',aliases:'业务别称与常见问法（可选，用分号分隔）',relations:'业务关系（可选，按原文核对）'}
  const levels={proposal:'待验证建议',reported:'本人报告',artifact:'有产物可核'}
  const kinds={experience:'经验',policy:'制度',document:'资料'}
  function choice(label,options,value,set){
    return h('label',null,label,h('select',{value,style:fieldStyle,onChange:e=>set(e.target.value)},
      ...Object.entries(options).map(([k,v])=>h('option',{key:k,value:k},v))))
  }
  async function write(path,values){
    return request(path,{...values,confirm:true,request:crypto.randomUUID()})
  }
  function Editor({draft,previous,data,done,cancel,alias}){
    const source=draft?.payload||previous?.conditions||{}
    const [form,set]=useState({evidence_level:'proposal',...source})
    const [linked,links]=useState([])
    const basis=linked.find(r=>r.id===draft?.basis_version)
    const needed=[...(draft?.basis_version?[draft.basis_version]:[]),...(previous?.dependencies||draft?.dependencies||[])]
    useEffect(()=>{
      if(!needed.length)return
      let alive=true
      request('me/basis',{ids:needed}).then(v=>{
        if(!alive)return
        links(v.items)
        if(v.items.length!==new Set(needed).size)note('关联依据已变化，请刷新后重新核对。')
        const ref=v.items.find(x=>x.id===draft?.basis_version)||v.items[0]
        if(ref)target(ref.audience)
      }).catch(e=>{if(alive)note(e.message)})
      return ()=>{alive=false}
    },[draft?.revision,previous?.id])
    const [audience,target]=useState(basis?.audience||previous?.audience||(data?.audiences?.length===1?data.audiences[0]:''))
    const [deps,select]=useState(previous?.dependencies||draft?.dependencies||[])
    const [error,note]=useState(''),[pending,busy]=useState(false)
    const available=[...new Map([...(data?.records||[]),...linked].map(v=>[v.id,v])).values()].filter(r=>r.state==='active'&&r.audience===audience&&r.id!==previous?.id&&r.id!==basis?.id)
    const field=(key,label)=>h('label',{key},label,h('textarea',{rows:key==='method'?4:2,
      style:fieldStyle,value:form[key]||'',maxLength:key==='title'?180:['aliases','relations'].includes(key)?179:4000,
      onChange:e=>set({...form,[key]:e.target.value})}))
    useEffect(()=>{
      if(previous?.state!=='active')return
      let alive=true
      async function original(){
        const path='releases/'+previous.id+'/read'
        const first=await request(path)
        const parts=[first.text]
        for(const section of first.sections.slice(1)){
          if(!alive)return
          parts.push((await request(path,{section})).text)
        }
        const recovered={}
        for(const block of parts.join('\n').split(/^### /m)){
          const [title,...lines]=block.split('\n')
          const key=Object.keys(fields).find(k=>fields[k]===title.trim())
          if(key)recovered[key]=lines.join('\n').trim()
        }
        if(alive)set(current=>({...recovered,...current}))
      }
      original().catch(()=>{if(alive)note('暂时无法载入原文，请重新核对后修订。')})
      return ()=>{alive=false}
    },[previous?.id])
    const submit=async()=>{
      if(pending)return
      const keys=['scenario','method','limit']
      if(!previous)keys.push('title')
      if(previous)keys.push('reason')
      if(form.evidence_level!=='proposal')keys.push('observed_result')
      if(keys.some(k=>!form[k]?.trim()))return note('请补全标题、场景、做法与限制。实践请填写结果，修订请说明原因。')
      busy(true)
      try{
        if(draft)await write('me/drafts/'+draft.id+'/share',{edits:form,revision:draft.revision,basis_digest:basis?.digest,audience,dependencies:deps})
        else if(previous)await write('experiences/'+previous.id+'/revisions',
          {edits:form,digest:previous.digest,dependencies:deps,reason:form.reason})
        else await write('me/practice',{...form,alias})
        await done()
      }catch(e){note(e.message)}finally{busy(false)}
    }
    return h('div',{style:{fontWeight:400,lineHeight:1.5}},...Object.entries(fields)
      .filter(([k])=>!['relations','aliases','interpretation','suggestion'].includes(k)&&(k!=='title'||(!previous&&!basis))).map(([k,label])=>field(k,label)),
      h('details',{open:!!(source.interpretation||source.suggestion)},h('summary',null,'判断与未验证建议（可选）'),
        field('interpretation',fields.interpretation),field('suggestion',fields.suggestion)),
      h('details',{open:!!(source.aliases||source.relations)},h('summary',null,'业务叫法与关系'),
        field('aliases',fields.aliases),field('relations',fields.relations),
        h('small',null,'仅保留原文支持的业务关系，例如“培训班|春季班|提供|席位|旁听席”。请勿填写个人信息。')),
      choice('证据性质',draft?.auto?{proposal:levels.proposal,reported:levels.reported}:levels,form.evidence_level,v=>set({...form,evidence_level:v})),
      previous&&field('reason','本次为什么修订'),
      basis&&h('p',null,'将更新「'+basis.title+'」第 '+basis.version+' 版 · '+basis.audience),
      draft&&!draft.basis_version&&choice('分享范围',{'':'请选择授权范围',...Object.fromEntries(data.audiences.map(a=>[a,a]))},audience,v=>{
        target(v);select(draft.dependencies||[])
      }),
      draft?.derivation&&h('p',null,draft.derivation+' · 请补充自己的方案与边界。原经验各自保留。'),
      (draft||previous)&&h('details',{open:!!deps.length},h('summary',null,'关联依据 · '+deps.length),
        h('p',null,'以下来源变化后，这份经验将暂停引用。只勾选实际依赖的依据。'),
        ...available.map(r=>h('label',{key:r.id,style:row},h('input',{type:'checkbox',checked:deps.includes(r.id),
          disabled:draft?.dependencies?.includes(r.id),onChange:e=>select(e.target.checked?[...deps,r.id]:deps.filter(id=>id!==r.id))}),
          r.title+' · v'+r.version,
          draft?.derivation&&deps.includes(r.id)&&h('small',null,[r.conditions.method,r.conditions.limit].filter(Boolean).join(' / ')))),
        h('p',null,'只分享上述脱敏文字。请移除姓名、薪酬和联系方式。模型仅能参考已获外发许可的内容。')),
      draft?.auto&&button('保存为个人稿',async()=>{
        try{await write('me/drafts/'+draft.id+'/keep',{revision:draft.revision,edits:form});await done('keep')}catch(e){note(e.message)}
      }),
      error&&h('p',{role:'status'},error),
      h('button',{type:'button',style:{...fieldStyle,cursor:'pointer',fontWeight:600},onClick:submit,
        disabled:pending||needed.some(k=>!linked.some(v=>v.id===k))||!!(draft&&(!audience||deps.some(k=>!available.some(v=>v.id===k))))},
        pending?'提交中…':basis?'确认修订 v'+basis.version+' · '+basis.audience:draft?'确认分享到 '+audience:previous?'确认提交新版本':'保存本人私稿'),
      cancel&&button('取消',cancel))
  }
  function Notes({source:r,delivery,sessionKey,review=false}){
    const [info,set]=useState(r),[msg,say]=useState(''),[busy,lock]=useState(false)
    const [text,edit]=useState(r.annotation?.text||''),[shared,share]=useState(!!r.annotation?.shared)
    const [exception,warn]=useState(!!r.annotation?.exception)
    const [form,revise]=useState(r.practice_form||{})
    const update=(key,value)=>revise(old=>({...old,[key]:value}))
    const [result,choose]=useState(r.outcomes||''),[used,select]=useState(false)
    const adjustResult=value=>{
      choose(value)
      if(value==='adapted')update('variant','variant')
    }
    const act=async(kind,fields)=>{
      if(busy)return
      lock(true)
      try{
        const res=await write('experiences/'+r.id+'/'+kind,{...fields,digest:r.digest,receipt:r.receipt,delivery})
        set(a=>({...a,...res}))
        if(kind==='outcomes'&&!fields.value){
          revise({seq:res.practice_form?.seq})
          say('已撤回结果')
        }else say('已保存，可再次修改')
      }catch(e){say(e.message)}finally{lock(false)}
    }
    const useOnce=async()=>{
      try{
        await request('pick',{sessionId:sessionKey,id:r.id,remove:used})
        select(!used);say(used?'已取消':'仅供本会话下一次提问参考')
      }catch(e){say(e.message)}
    }
    const anchor=require('react').useRef(null)
    useEffect(()=>{
      if(review||!delivery||r.author||!anchor.current||!window.IntersectionObserver)return
      const watcher=new IntersectionObserver(entries=>{
        if(entries.some(x=>x.isIntersecting)&&document.visibilityState==='visible'){
          watcher.disconnect()
          write('experiences/'+r.id+'/exposure',{digest:r.digest,delivery,receipt:r.receipt,value:'viewed'}).catch(()=>{})
        }
      })
      watcher.observe(anchor.current)
      return ()=>watcher.disconnect()
    },[r.receipt])
    if(r.kind!=='experience')return null
    return h('div',{ref:anchor},
      sessionKey&&button(used?'取消本次参考':'用于下次提问',useOnce),
      !review&&button(info.saved?'取消收藏':'收藏',()=>act('bookmark',{saved:!info.saved})),
      !review&&h('details',null,h('summary',null,'补充意见'+(info.comments?.length?' · '+info.comments.length:'')),
        ...(info.comments||[]).map((c,i)=>h('p',{key:i},(c.exception?'例外待核对 · ':'同事补充 · ')+c.text)),
        h('textarea',{value:text,style:fieldStyle,maxLength:600,placeholder:'说明条件或不同做法，默认仅本人可见',onChange:e=>edit(e.target.value)}),
        h('label',null,h('input',{type:'checkbox',checked:exception,onChange:e=>warn(e.target.checked)}),' 可能影响判断的例外'),
        h('br'),h('label',null,h('input',{type:'checkbox',checked:shared,onChange:e=>share(e.target.checked)}),' 分享给当前有权阅读本版的同事'),
        h('div',null,button('保存批注',()=>act('annotation',{text,shared,exception,expected:info.annotation?.seq||0})),
          info.annotation?.text&&button('撤回批注',()=>{edit('');share(false);act('annotation',{text:'',expected:info.annotation.seq})}))),
      delivery&&!r.author&&h('details',review?{open:true}:null,h('summary',null,'后来用过吗？可选填结果'),
        choice('后续情况',{'':'不记录或撤回',unused:'未采用',compare:'仅作对照',avoid:'帮助避坑',adapted:'调整后使用',adopted:'已采用待观察',effective:'有效',problem:'遇到问题'},result,adjustResult),
        h('details',null,h('summary',null,'补充适用条件与日期（可选）'),
        choice('场景',{unknown:'暂不确定',same:'原场景',other:'其他场景'},form.scene||'unknown',v=>update('scene',v)),
        choice('实际做法',{unknown:'暂不确定',same:'原方法',variant:'调整方案'},form.variant||'unknown',v=>update('variant',v)),
        choice('地点',{unknown:'未填写',local:'本地',remote:'异地',multiple:'跨地点'},form.place||'unknown',v=>update('place',v)),
        choice('渠道',{unknown:'未填写',onsite:'现场',online:'线上',mixed:'混合'},form.channel||'unknown',v=>update('channel',v)),
        h('label',null,'实践日期（可选）',h('input',{type:'date',value:form.occurred||'',onChange:e=>update('occurred',e.target.value)})),
        h('input',{style:fieldStyle,placeholder:'可选，粘贴同一事项的匿名码',maxLength:16,value:form.episode||'',
           onChange:e=>update('episode',e.target.value.toUpperCase())}),
        button('为新事项生成匿名码',()=>update('episode',crypto.randomUUID().replaceAll('-','').slice(0,16).toUpperCase())),
        h('p',null,'同一次实践请使用相同匿名码。留空时只算报告。可在原回答或本会话回顾里更正。')),
        h('label',null,h('input',{type:'checkbox',checked:!!form.share,onChange:e=>update('share',e.target.checked)}),
          ' 同意将结果汇总供获准的模型和原作者参考，不含匿名码'),
        form.share&&h('label',null,h('input',{type:'checkbox',checked:!!form.timeline,onChange:e=>update('timeline',e.target.checked)}),' 允许将结构化结果加入本版变化记录'),
        h('label',{style:{display:'block'}},h('input',{type:'checkbox',checked:!!form.credit,onChange:e=>update('credit',e.target.checked)}),' 同意本事项用于贡献积分和经验榜（同一事项共用匿名码，无码不计）'),
        button('更新结果',()=>act('outcomes',{value:result,expected:info.practice_form?.seq||0,
          episode:form.episode||'',occurred:form.occurred||'',scene:form.scene||'unknown',
          place:form.place||'unknown',channel:form.channel||'unknown',variant:form.variant||'unknown',credit:!!form.credit,timeline:!!form.share&&!!form.timeline,share_result:!!form.share,author_summary:!!form.share})),
        !review&&h('div',null,'如果这是一条延伸建议',button('有启发',()=>act('extension_vote',{value:'useful'})),
        button('偏题',()=>act('extension_vote',{value:'off_topic'})),info.extension_vote&&button('撤回意见',()=>act('extension_vote',{value:''})))),
      h('small',{role:'status'},msg))
  }
  // Read on explicit open only. A previous answer may have lost its source since the list loaded.
  function ExperienceReview({sessionKey}){
    const [list,show]=useState(null),[selection,select]=useState(null),[status,note]=useState('')
    const generation=require('react').useRef(0)
    function clear(){
      generation.current++
      show(null);select(null);note('')
    }
    useEffect(()=>{
      const hide=()=>{if(document.visibilityState==='hidden')clear()}
      document.addEventListener('visibilitychange',hide)
      return ()=>{generation.current++;document.removeEventListener('visibilitychange',hide)}
    },[])
    async function open(item){
      const ticket=++generation.current
      select(null);note('正在核对引用…')
      if(!item)show(null)
      try{
        const r=await request(item?'delivery':'review',{sessionId:sessionKey,messageId:item?.messageId})
        if(ticket!==generation.current)return
        if(!item){
          show(r.items);note(r.items.length?'':'本会话暂无可回顾的已引用经验。')
          return
        }
        const source=r.sources?.find(x=>x.cited&&!x.author&&x.kind==='experience'&&x.id===item.id&&x.version===item.version)
        if(!source)throw Error('来源已变化，请重新核对。')
        select({source,delivery:r.delivery});note('')
      }catch(e){if(ticket===generation.current){show(null);note(e.message)}}
    }
    return h('details',{onToggle:e=>{if(e.target===e.currentTarget)e.currentTarget.open?open():clear()}},
      h('summary',null,'本会话参考过的经验'),
      h('small',null,'可回来补充实际结果。只列仍可见的他人经验。'),
      button('重新核对',()=>open()),status&&h('p',{role:'status'},status),
      ...(list||[]).map(item=>h('div',{key:item.messageId+':'+item.id},
        button(item.title+' · v'+item.version+' · '+new Date(item.at*1000).toLocaleString('zh-CN'),()=>open(item)))),
      selection&&h('article',null,h('strong',null,selection.source.title+' · v'+selection.source.version),
        h('details',null,h('summary',null,'核对引用原文 · 第 '+selection.source.section+' 段'),
          h('p',{style:{whiteSpace:'pre-wrap'}},selection.source.text)),h(Timeline,{source:selection.source}),
        h(Notes,{...selection,review:true,key:selection.delivery+':'+selection.source.id})))
  }
  function Feedback({source,delivery,draft,done}){
    const [allow,consent]=useState(!!source.rating_shared)
    const [state,update]=useState(source.feedback||{})
    const [use,purpose]=useState(source.feedback?.use||'')
    const [reason,why]=useState(state.reason||''),[outcome,result]=useState(state.outcome||'')
    const [note,edit]=useState(draft?.payload.note||source.feedback?.note||''),[msg,say]=useState('')
    const [pending,busy]=useState(false)
    const rate=async value=>{
      if(pending)return
      busy(true)
      try{
        const res=await write('experiences/'+source.id+'/feedback',{value,expected:state.seq||0,
          use:value==='retracted'?'':use,reason:value==='unsuitable'?reason:'',note,delivery,receipt:source.receipt,digest:source.digest,
          share_result:allow,author_summary:allow,draft:draft?.id,outcome:value==='retracted'?'':outcome})
        update(res.feedback);if(value==='retracted')purpose('');say(value==='retracted'?'已撤回评价':'已记录，可修改或撤回')
        if(value==='retracted'){edit('');why('');result('')}
        if(done)await done()
      } catch(e){say(e.message)}finally{busy(false)}
    }
    if(source.kind!=='experience'||source.author)return null
    return h('div',null,h('div',null,delivery?'这条经验对本次工作有用吗？':'评价这次阅读，不计为实际采用'),
      delivery&&h('label',{style:{fontSize:12}},h('input',{type:'checkbox',checked:allow,onChange:e=>consent(e.target.checked)}),' 汇总选项供作者和获准模型参考，不含备注'),
      h('details',{open:draft?true:undefined},h('summary',null,'补充原因或私人备注'),
        choice('不适用原因',{'':'未填写',scope:'场景不符',missing:'遗漏条件',stale:'可能过时',policy:'制度冲突',other:'其他'},reason,why),
        h('textarea',{style:fieldStyle,placeholder:'本人备注，只写脱敏说明',value:note,maxLength:600,onChange:e=>edit(e.target.value)})),
      button((state.value==='helpful'?'✓ ':'')+'有帮助',()=>rate('helpful')),
      button((state.value==='unsuitable'?'✓ ':'')+'不适用',()=>rate('unsuitable')),
      state.value&&state.value!=='retracted'&&button('撤回评价',()=>rate('retracted')),
      h('span',{role:'status'},pending?'提交中…':msg))
  }
  function PrivateDraft({draft:d,data,done}){
    const [editor,edit]=useState(false),[msg,note]=useState(''),[busy,lock]=useState(false)
    const p=d.payload
    const audience=data.audiences.length===1?data.audiences[0]:null
    async function act(action){
      if(busy)return
      lock(true)
      try{
        await write('me/drafts/'+d.id+'/'+action,{revision:d.revision,audience,dependencies:d.dependencies})
        await done(action)
      }catch(e){note(e.message)}finally{lock(false)}
    }
    return h('section',{style:{...fieldStyle,padding:14,borderRadius:12}},
      h('small',null,d.kept?'本人保留 · 仅自己可见':'已整理 · 仅自己可见'),
      h('h4',{style:{margin:'6px 0'}},p.title),
      editor?h(Editor,{draft:d,data,done:action=>done(action||'share'),cancel:()=>edit(false)}):h('div',null,
        ...Object.entries(fields).filter(([k])=>k!=='title'&&p[k]).map(([k,label])=>
          h('p',{key:k,style:{margin:'5px 0'}},h('strong',null,label+'　'),p[k])),
        d.support&&!d.kept&&h('small',null,'材料来自本人的 '+new Set(Object.values(d.support).flat()).size+' 段陈述。引用位置不随稿分享。'),
        h('p',null,levels[p.evidence_level],' · 仅分享以上文字。请核对适用范围和个人信息。'),
        d.signals&&h('small',null,' 复盘 '+(d.signals.turns||1)+' 轮 · 工具操作 '+(d.signals.tools||0)+' 次 · 更正线索 '+(d.signals.changes||0)+' 次。操作完成不代表实际有效。'),
        p.evidence_level==='proposal'&&h('p',null,'纠正建议 · 待观察结果，不计入有效实践。'),
        d.suggested_revision&&h('p',null,'这可能是对原方法的补充。请先核对旧版。'),
        !data.audiences.length&&h('small',null,'当前没有可投稿的范围。'),
        !busy&&h('div',{style:row},
          audience&&d.auto&&p.evidence_level==='reported'&&!d.suggested_revision&&!d.dependencies?.length&&button('分享给 '+audience,()=>act('share')),
            button(d.basis_version?'核对并修订':data.audiences.length>1?'编辑并选择范围':'编辑',()=>edit(true)),
          d.auto&&!d.kept&&button('仅自己保留',()=>act('keep')),
          button('忽略此稿',()=>act('dismiss')))),
      msg&&h('p',{role:'status'},msg))
  }
  // Batch assistant badges per visible session. No transcript, tool calls or draft text in the check.
  const inbox=new Map()
  function watchDraft(sid,id,set){
    if(!sid||!id)return
    if(!inbox.has(sid)){
      const listeners=new Map()
      const tick=async()=>{
        if(document.visibilityState!=='visible'||!listeners.size)return
        try{
          const keys=[...listeners.keys()].reverse()
          let pendingWork=false
          for(let i=0;i<keys.length;i+=100){
            const ids=keys.slice(i,i+100)
            const result=await request('capture/state',{sessionId:sid,ids})
            pendingWork ||= result.waiting
            for(const key of ids){
              const cited=result.refs?.[key]||0,read=result.reads?.[key]||0
              const status=result.unconfirmed?.includes(key)?'来源待核对':cited?'参考 '+cited+' 条'+(read>cited?' · 另查阅 '+(read-cited)+' 条':''):
                read?'查阅 '+read+' 条':result.ids?.includes(key)?'经验草稿':''
              listeners.get(key)?.(result.ids?.includes(key)&&status!=='经验草稿'?status+' · 经验草稿':status)
            }
          }
          if(listeners.size&&(pendingWork||batch.count<6)){
            clearTimeout(batch.timer)
            batch.timer=setTimeout(tick,batch.count++<4?2400:pendingWork?6500:20000)
          }
        }catch{if(listeners.size&&batch.count++<6)batch.timer=setTimeout(tick,3500)}
      }
      const batch={listeners,tick,count:0}
      inbox.set(sid,batch)
      document.addEventListener('visibilitychange',tick)
    }
    const group=inbox.get(sid)
    group.listeners.set(id,set)
    clearTimeout(group.timer)
    group.count=0
    group.timer=setTimeout(group.tick,700)
    return ()=>{
      group.listeners.delete(id)
      if(!group.listeners.size){
        clearTimeout(group.timer)
        document.removeEventListener('visibilitychange',group.tick)
        inbox.delete(sid)
      }
    }
  }
  function Answer({messageId,sessionKey}){
    const [pending,badge]=useState(0)
    useEffect(()=>watchDraft(sessionKey,messageId,badge),[sessionKey,messageId])
    const [data,set]=useState(null),[edit,show]=useState(false)
    const open=async()=>{
      set({loading:true})
      try{set(await request('delivery',{sessionId:sessionKey,messageId}))}
      catch(e){set({error:e.message})}
    }
    const close=()=>{set(null);show(false)}
    const completed=async action=>{
      await open()
      set(v=>({...v,notice:action==='share'?'已提交分享，正在加工。':action==='dismiss'?'已忽略此稿。':'已保存。'}))
    }
    if(!pending&&!data)return null
    return h('span',null,h('button',{type:'button',onClick:open,style:{border:'none',background:'transparent',font:'inherit',color:'inherit',fontSize:12,cursor:'pointer',opacity:.8,whiteSpace:'nowrap'}},pending+' ›'),
      data&&h('dialog',{ref:el=>{if(el&&!el.open)el.showModal()},onCancel:close,
        style:{border:'none',borderRadius:16,width:'min(560px,90vw)',maxHeight:'78vh',padding:22,lineHeight:1.6,
          textAlign:'left',whiteSpace:'normal',overflowWrap:'anywhere',boxShadow:'0 14px 60px #0003'}},
        h('div',{style:{...row,justifyContent:'space-between'}},h('strong',null,'本次回答 · 依据与经验'),button('关闭',close)),
        data.loading?'正在核对…':data.error||null,
        ...Array.from(new Set((data.sources||[]).map(r=>r.id))).map(id=>{
          const sections=data.sources.filter(r=>r.id===id)
          const r=sections.find(v=>v.cited)||sections[0]
          return card(r.receipt,(r.cited?'引用 · ':'查阅未引 · ')+kinds[r.kind]+' · '+r.title+' v'+r.version+' · 第 '+r.section+' 段',
          null,h(Timeline,{source:r}),r.warning&&h('strong',null,r.warning),
          r.comments?.some(c=>c.exception)&&h('small',null,'同事补充了例外，待核对'),
          h('details',null,h('summary',null,'查看原文'),h('div',{style:{whiteSpace:'pre-wrap'}},r.text)),
          r.cited?h(Feedback,{source:r,delivery:data.delivery}):null,
          h(Notes,{source:r,delivery:data.delivery,sessionKey}),
          ...sections.filter(part=>part!==r).map(part=>h('details',{key:part.receipt},h('summary',null,(part.cited?'引用':'查阅')+' · 第 '+part.section+' 段'),
            h('div',{style:{whiteSpace:'pre-wrap'}},part.text))))
        }),
        data.status==='empty'&&h('p',null,'本次回答暂无可核对的组织引用。'),
        data.notice&&h('p',{role:'status'},data.notice),
        ...(data.drafts||[]).map(d=>h(PrivateDraft,{key:d.revision,draft:d,data,done:completed})),
        !edit&&!data.drafts?.length&&button('留作经验',()=>show(true)),
        data.capture?.enabled&&button(data.paused?'恢复本会话整理':'暂停本会话整理',async()=>{
          const result=await request('capture/pause',{sessionId:sessionKey,paused:!data.paused});set({...data,...result})
        }),
        edit&&h(Editor,{alias:data.delivery,done:()=>{show(false);set({...data,error:'已存本人私稿，可在组织智慧侧栏核对。'})},cancel:()=>show(false)})))
  }
  function Progress({sessionKey}){
    const [value,set]=useState(null)
    useEffect(()=>{
      if(!sessionKey)return
      let disposed=false,timer
      async function update(){
        if(document.visibilityState==='visible'){
          const result=await request('progress',{sessionId:sessionKey}).catch(()=>null)
          if(!disposed)set(result?.summary||null)
        }
        if(!disposed)timer=setTimeout(update,2500)
      }
      update()
      return ()=>{disposed=true;clearTimeout(timer)}
    },[sessionKey])
    if(!value)return null
    return h('details',{style:{marginBlock:8}},
      h('summary',null,value.waiting?'等待你在对话中处理权限':'本次查证 · 已打开 '+value.opened+' 条原文'),
      h('small',null,'已用 '+value.seconds+' 秒 · 发起检索 '+value.searches+' 次 · 追溯关系 '+value.relations+' 次 · 原文回执 '+value.opened+' 条'))
  }

  const money=n=>'¥'+(n/100000000).toFixed(6).replace(/0{1,4}$/,'')
  function Timeline({source}) {
    const [day,change]=useState('')
    if(!source.timeline)return source.history_status?h('small',null,source.history_status):null
    const shown=day?source.timeline.filter(t=>t.known&&t.known.slice(0,10)<=day&&(!t.correction||t.correction.slice(0,10)<=day)):source.timeline
    const label={valid:'生效',end:'至',published:'系统发布',known:'已知',correction:'更正',occurred:'实践'}
    return h('details',null,h('summary',null,'变化与适用条件'),
      h('label',null,'截至哪天已知 ',h('input',{type:'date',value:day,onChange:e=>change(e.target.value)})),
      day&&button('看全部',()=>change('')),
      day&&h('p',null,'只筛选已知变化。当前原文和适用条件不能倒推当时的规定。'),
      day&&!shown.length&&h('small',null,'没有可核实的当时记录。'),
      ...shown.map((item,i)=>h('p',{key:i},item.change,' · ',item.scope,item.condition?' · '+item.condition:'',
        h('br'),h('small',null,Object.entries(label).filter(([k])=>item[k]).map(([k,v])=>v+' '+item[k].replace('T',' ').replace('+08:00','')).join(' · '),' · 第 '+item.section+' 段'))))
  }
  function Colleagues(){
    const [data,set]=useState(),[notice,tell]=useState(''),[open,show]=useState()
    async function load(e){
      if(!e.currentTarget.open)return
      show(null);set(null);tell('正在核对可见经验…')
      try{set(await request('me/board',{}));tell('')}catch(e){tell(e.message)}
    }
    const one=(r,i)=>card(r.id+i,(r.rank?'第 '+r.rank+' · ':'')+r.title+' v'+r.version,
      [r.method,r.condition,r.benefited?r.benefited+' 位同事报告受益':'',r.reason?r.reason+' +'+r.points:''].filter(Boolean).join(' · '),
      button('查看依据',async()=>{
        show(null)
        try{const v=await request('releases/'+r.id+'/read',{digest:r.digest});show({...v,id:r.id})}
        catch(e){set(null);tell(e.message)}
      }),open?.id===r.id&&h('div',null,open.text,h(Timeline,{source:open})))
    return h('details',{onToggle:load},h('summary',null,'同事经验'),notice,data&&h('div',null,
      h('p',null,'近期有帮助'),...(data.ranking.length?data.ranking.map(one):['可公开样本不足']),
      h('p',null,'最近改进'),...data.improved.map(one),
      h('p',null,'我的贡献 · '+data.points+' 分'),...data.reasons.map(one),h('small',null,'只统计获准的独立实践。同一人同一做法不重复计分。仅供试算。')))
  }
  function Balance({sessionKey}){
    const [data,set]=useState(),[value,edit]=useState(''),[status,tell]=useState(''),[busy,working]=useState(false)
    async function sync(){
      set(null)
      try{set(await request('me/wallet',{sessionId:sessionKey}))}catch(e){tell(e.message)}
    }
    async function run(action,fields={}){
      if(busy)return
      working(true)
      try{
        await write('me/balance',{sessionId:sessionKey,action,...fields})
        edit('');tell(action==='request'?'补额申请已登记。':'已更新。');await sync()
      }catch(e){tell(e.message)}finally{working(false)}
    }
    const n=/^\d{1,5}(?:\.\d{1,2})?$/.test(value)?Math.round(Number(value)*100)*1000000:0
    const labels={credit:'到账',reserve:'预留',settled:'实扣',refund:'退回',refund_failed:'退款待核'}
    return h('details',{onToggle:e=>{if(e.currentTarget.open)sync()}},h('summary',null,'额度与明细'),
      h('small',{role:'status'},status),data&&(data.enabled?h('div',null,
        h('p',null,'公司可用 '+money(data.available.company+data.available.reward)+' · 个人可用 '+money(data.available.personal)+' · 待结算 '+money(data.pending)),
        h('small',null,'其中贡献奖励 '+money(data.available.reward)+'。公司额度先用，后台整理由组织承担。'),
        button('申请补额',()=>run('request')),
        data.simulation&&h('div',null,h('p',null,'模拟账户 · 不收取真实款项'),
          h('input',{style:fieldStyle,inputMode:'decimal',placeholder:'金额（元）',value,onChange:e=>edit(e.target.value)}),
          !!n&&button('模拟充值 '+money(n),()=>run('purchase',{amount:n})),
          data.rate&&h('small',null,'每百万词元输入 / 缓存命中 / 输出 '+[data.rate.input,data.rate.cache,data.rate.output].map(x=>money(x*1e6)).join(' / ')),
          data.approved?button('停止自费 · 余 '+money(data.approved),()=>run('cancel')):
            !!n&&data.rate&&button('仅授权本会话下一项任务自费最多 '+money(n),()=>run('authorize',{amount:n,rate:data.rate})),
          ...data.orders.map(o=>h('div',{key:o.id},button('原路模拟退回 '+money(o.left),()=>run('refund',{order:o.id,amount:o.left}))))),
        ...data.lines.map((l,i)=>h('p',{key:i},new Date(l.at*1000).toLocaleString(),' · ',labels[l.action],money(l.amount),
           l.charges?' · 其中个人 '+money(l.charges.personal||0):''))):'当前由组织统一结算。'))
  }

  function useLocalMemory(note,sessionKey){
    const [local,setLocal]=useState(null)
    const guard=require('react').useRef({generation:0,timer:null,offset:null})
    function clear(){
      const g=guard.current
      clearTimeout(g.timer)
      g.offset=null
      g.generation++
    }
    useEffect(()=>{
      setLocal(null)
      return clear
    },[sessionKey])
    function recheckLocal(){
      const g=guard.current
      if(g.offset!==null)void loadLocal(g.offset)
    }
    async function loadLocal(offset=0,forget){
      if(forget&&!window.confirm('停止在新回答中引用此条本机记忆？原始会话、已发送的上下文和历史版本仍保留。'))return
      clear()
      setLocal(null)
      const g=guard.current,stamp=g.generation
      g.offset=offset
      let expires=0
      async function rpc(method,args){
        const path='/dsh-memory/rpc/'+method,body=JSON.stringify(args)
        const r=window.__XZ_POST__?new Response(...await window.__XZ_POST__(path,body)):await fetch(path,
          {method:'POST',credentials:'same-origin',redirect:'error',headers:{'Content-Type':'application/json','X-XZ-Panel':'1'},body})
        if(!r.ok)throw Error()
        const result=await r.json()
        expires=Number(r.headers.get('x-xz-memory-until'))*1000
        if(!result.ok||!Number.isSafeInteger(expires)||expires<=Date.now())throw Error()
        return result.value
      }
      try{
        if(forget){
          if(!(await rpc('records-delete',{ids:[forget]})).deleted)throw Error()
        }
        const {items,hasMore}=await rpc('list-records',{limit:10,offset,retired:false})
        if(stamp!==g.generation)return
        function expire(){
          if(stamp!==g.generation)return
          const left=expires-Date.now()
          if(left<=0){clear();setLocal(null);note('本机记忆授权已结束。');return}
          g.timer=setTimeout(expire,Math.min(left,2147483647))
        }
        setLocal({items,offset,hasMore,expires,sessionKey})
        expire()
      }catch{if(stamp!==g.generation)return;clear();setLocal(null);note('本机记忆暂不可用。请检查登录时是否勾选本机长期记忆，或联系管理员核对授权。')}
    }
    return {local:local?.sessionKey===sessionKey&&local?.expires>Date.now()?local:null,loadLocal,recheckLocal}
  }

  // A small host-native form also works in desktop shells without window.prompt.
  function ReviewForm({entry,submit,cancel}){
    const [text,edit]=useState(entry.value),[day,date]=useState(new Date().toLocaleDateString('sv-SE'))
    const [error,fail]=useState(''),[waiting,wait]=useState(false)
    async function next(){
      if(waiting)return
      if(!text.trim())return fail('请先填写内容。')
      if(entry.file&&!day)return fail('请选择生效日期。')
      wait(true)
      try{await entry.save(text.trim(),day);submit()}
      catch(e){fail(e.message)}
      finally{wait(false)}
    }
    return h('dialog',{ref:el=>{if(el&&!el.open)el.showModal()},onCancel:e=>{e.preventDefault();if(!waiting)cancel()},
      style:{width:'min(440px,90vw)',border:'none',borderRadius:14,padding:20,lineHeight:1.6}},
      h('strong',null,entry.title),h('p',null,entry.hint),
      h('label',null,entry.file?'资料名称':'内容',h('textarea',{value:text,readOnly:entry.locked,rows:entry.file?2:5,
        onChange:e=>edit(e.target.value),style:fieldStyle})),
      entry.file&&h('label',null,'生效日期（本机时区）',h('input',{type:'date',style:fieldStyle,value:day,onChange:e=>date(e.target.value)})),
      error&&h('p',{role:'alert'},error),button('取消',()=>{if(!waiting)cancel()}),button(waiting?'处理中…':entry.action,next))
  }
  function Panel({sessionKey}){
    const [data,set]=useState(null),[message,note]=useState('连接中…'),[read,show]=useState(null)
    const [editing,edit]=useState('')
    const [form,ask]=useState(null)
    const [comparison,review]=useState(null)
    const [sources,choose]=useState([])
    const [deriving,creating]=useState(false)
    const [privateOpen,expand]=useState(false)
    const [reviewEpoch,resetReview]=useState(0)
    async function derive(){
      if(deriving||!sources.length)return
      creating(true)
      try{
        await write('me/derive',{sources:sources.map(x=>x.id),sources_digest:Object.fromEntries(sources.map(x=>[x.id,x.digest]))})
        choose([]);expand(true);await refresh();note('新稿在「我的私稿与建议」中，原经验已保留。')
      }catch(e){note(e.message)}finally{creating(false)}
    }
    const [filter,filterBy]=useState({term:'',page:1,saved:false})
    const [term,type]=useState('')
    const {local,loadLocal,recheckLocal}=useLocalMemory(note,sessionKey)
    async function refresh(nextFilter){
      recheckLocal()
      const selection=nextFilter||filter
      if(nextFilter){filterBy(nextFilter);show(null);review(null);if(filter.page!==selection.page||filter.saved!==selection.saved||filter.term!==selection.term)return}
      try { const next=await request('me/panel',selection);set(next); note(next.stale?'当前对话包含已变更的资料或偏好。请重新连接，使用干净的上下文继续。原会话保留在原空间。':'') }
      catch(e){set(null);show(null);note(e.message)}
    }
    useEffect(()=>{
      refresh()
      const recheck=()=>{if(document.visibilityState==='visible'){show(null);review(null);refresh()}}
      document.addEventListener('visibilitychange',recheck)
      return ()=>document.removeEventListener('visibilitychange',recheck)
    },[filter.page,filter.term,filter.saved])
    async function confirmAction(path,fields,label){
      if(label&&!window.confirm(label)) return
      try {
        const outcome=await request(path,{...fields,confirm:true,request:crypto.randomUUID()})
        show(null)
        review(null)
        await refresh()
        if(outcome.status==='local_project') note('请把已核对的约定写入当前项目的 AGENTS.md。不会保存为个人偏好。')
      } catch(e){
        if(!label)throw e
        set(null);show(null);note(e.message)
      }
    }
    async function open(item,section){
      try {show({...await request('releases/'+item.id+'/read',{section}),item})}
      catch(e){show(null);note(e.message)}
    }
    function upload(kind,old,audience){
      return h('label',{style:{display:'block',padding:'7px 0'}},
        old?'上传新版':(kind==='policies'?'上传制度 · ':'上传资料 · ')+audience,
        h('input',{type:'file',style:{display:'block',maxWidth:'100%'},accept:'.txt,.md,.docx,.xlsx,.pdf',
          async onChange(event){
            const file=event.target.files[0]
            event.target.value=''
            if(!file)return
            if(file.size>8000000 || !file.size){note('请选择 8 MB 以内的非空文件。');return}
            ask({file:true,locked:!!old,value:old?.title||file.name,title:old?'提交新版':'提交组织资料',
              hint:file.name+' · 范围 '+audience+'。提交后进行加工，正式发布需另行确认。',action:'提交加工',
              async save(title,day){
                const effective=Date.parse(day+'T00:00:00')/1000
                if(!Number.isFinite(effective))throw Error('请核对日期。')
                const data=await new Promise((resolve,reject)=>{
                  const reader=new FileReader()
                  reader.onerror=()=>reject(Error('文件读取失败。'))
                  reader.onload=()=>resolve(String(reader.result).split(',')[1])
                  reader.readAsDataURL(file)
                })
                await confirmAction(kind+'/'+(old?.id||'new')+'/uploads',{filename:file.name,title,audience,effective,file:data})
              }})
          }}))
    }
    async function compare(item) {
      try{review({...await request('releases/'+item.id+'/compare'),id:item.id})}
      catch(e){review(null);note(e.message)}
    }
    function draft(d) {
      const p=d.payload
      const actions=[]
      if(d.auto&&d.action==='distill')return h(PrivateDraft,{key:d.revision,draft:d,data,done:refresh})
      if(d.action==='distill')actions.push(h(Editor,{draft:d,data,done:refresh}))
      if(d.action==='feedback'){
        const r=data.records.find(r=>r.id===p.target)
        if(r)actions.push(button('核对原文与反馈',()=>open(r)))
        if(r&&read?.item.id===r.id)actions.push(h(Feedback,{source:{...r,...read},draft:d,done:async()=>{show(null);await refresh()}}))
      }
      if(d.action==='assess')actions.push(button('给原作者提建议',()=>{
        ask({title:'给原作者提建议',hint:'仅发给有权查阅双方依据的首份经验作者。请先脱敏。',value:p.comparison,action:'发送建议',
          save:detail=>confirmAction('me/suggestions/'+d.id+'/decision',{choice:'propose',detail,revision:d.revision})})
      }))
      if(d.action==='suggest') actions.push(button(p.kind==='project'?'核对项目约定':'本人核对并保存',()=>{
        const project=p.kind==='project'
        ask({title:project?'项目约定':'我的长期偏好',value:p.text,action:project?'完成核对':'保存为个人偏好',
          hint:project?'仅供当前项目使用。核对后需自行写入项目约定，星舟不会修改文件。':'请核对原话及适用范围。仅本次需要时可取消。',
          save:text=>confirmAction('me/suggestions/'+d.id+'/decision',{choice:'save',revision:d.revision,text})})
      }))
      if(d.action==='suggest'&&p.kind==='preference')for(const m of data.memory){
        actions.push(button('替换「'+m.text.slice(0,14)+'」',()=>confirmAction('me/suggestions/'+d.id+'/decision',
          {choice:'save',revision:d.revision,text:p.text,replaces:m.id},'将「'+m.text+'」替换为「'+p.text+'」？')))
      }
      actions.push(button('忽略',()=>confirmAction('me/suggestions/'+d.id+'/decision',{choice:'ignore',revision:d.revision},'忽略这份建议？')))
      return card(d.id,p.title||({suggest:'待核对的建议',assess:'经验对照',feedback:'反馈草稿'})[d.action],
        [p.text,p.earlierQuote,p.currentQuote,p.note,p.comparison].filter(Boolean).join('\n'),...actions)
    }
    function record(r) {
      const active=r.state==='active', actions=[]
      if(r.autoShared)actions.push(h('small',null,'由本人授权自动提交 · '+r.audience))
      if(active) actions.push(button('查阅原文',()=>open(r)))
      if(active&&r.kind==='experience'&&data.audiences.includes(r.audience)){
        const marked=sources.some(x=>x.id===r.id)
        actions.push(h('details',null,h('summary',null,r.conditions.evolution||'在此基础上改进'),
          button(marked?'取消选择':'选作新稿依据',()=>{
            if(!marked&&sources.some(x=>x.audience!==r.audience))return note('请在同一个分享范围内选取。')
            choose(marked?sources.filter(x=>x.id!==r.id):[...sources,{id:r.id,digest:r.digest,audience:r.audience}])
          }),h('small',null,'可跨页选择多份，原经验各自保留。')))
      }
      if(r.family?.reports>1)actions.push(h('small',null,r.family.reports+' 份实践 · '+r.family.variants+' 种适用条件'))
      if(r.saved)actions.push(h('small',null,' 已收藏'))
      if(data.publisher&&r.kind!=='experience'){
        if(active){
          actions.push(upload(r.kind==='policy'?'policies':'documents',r,r.audience))
          actions.push(button('撤回',()=>confirmAction('releases/'+r.id+'/withdraw',{digest:r.digest},'确认撤回当前生效版本及其依据？')))
        }
        if(['queued','uploading','indexing','ready','review','reconcile'].includes(r.state))
          actions.push(button('取消本次提交',()=>confirmAction('releases/'+r.id+'/withdraw',
            {digest:r.digest,unpublished:true},'取消当前未发布资料并清除暂存？已送出的原件和历史备份按公司策略处理。')))
        if(r.state==='ready')actions.push(button('核对变更',()=>compare(r)))
        if(comparison?.id===r.id){
          const paths=comparison.paths.map(path=>path.map(point=>point.title+' v'+point.version).join(' → '))
          actions.push(h('div',{style:{whiteSpace:'pre-wrap',padding:'8px 0'}},
            comparison.diff.join('\n')+'\n可见关联\n'+(paths.join('\n')||'未发现可见关联')))
          actions.push(button('确认发布',()=>confirmAction('releases/'+r.id+'/publish',
            {digest:comparison.digest,comparison:comparison.comparison},'确认发布到 '+r.audience+'？原件保持只读。')))
        }
      }
      if(active&&r.related?.length)actions.push(h('details',null,h('summary',null,'可能相关 · 请核对适用条件'),
        ...r.related.slice(0,4).map(x=>h('p',{key:x.resource},x.title+' v'+x.version+' · '+[x.conditions.scenario,
          x.conditions.applies_to,x.conditions.limit,x.conditions.exceptions].filter(Boolean).join(' / ')))))
      if(r.author&&r.processing?.steps){
        const labels={questions:'问题',auto_tag:'标签',semantic_graph:'语义图',wiki:'Wiki',summary:'摘要'}
        const names={off:'未启用',done:'完成',unknown:'未确认',pending:'进行中',failed:'失败',skipped:'跳过'}
        actions.push(h('details',null,h('summary',null,'加工记录'),
          h('p',null,(r.processing.tags||[]).join(' · ')||'暂无分类'),
          ...Object.entries(r.processing.steps).map(([k,v])=>h('div',{key:k},labels[k]+' · '+names[v.state]))))
      }
      if(r.warning)actions.push(h('p',null,r.warning))
      if(r.indicators){
        const v=r.indicators
        actions.push(h('p',null,'展示 '+v.viewed+' · 引用 '+v.cited+' · 评价 '+v.rated+' · 有帮助 '+v.helpful+' · 帮助避坑 '+v.avoided+' · 明确采用 '+v.adopted+
          ' · 有效自报 '+v.effective+' / '+v.reported+' 份（按报告）'))
        const groups=r.practice?.['分组观察，不跨组累加']
        if(groups?.length)actions.push(h('details',null,h('summary',null,'共享实践 · 去重后 '+r.practice['本版去重事项']+' 件'),
          h('small',null,'仅含同意汇总的反馈。同一事项在不同做法下可分别观察，不跨组相加。'),
          ...groups.map(g=>h('p',{key:g.分支},[g.场景,g.方法,g.地点,g.渠道].filter(Boolean).join(' · '),
            ' ｜ '+g.报告+' 份报告，'+g.独立事项+' 件，有效 '+(g.有效||0)+'，困难 '+(g.困难||0)+'，分歧 '+(g.分歧||0),
            g.复核&&h('strong',null,'。'+g.复核)))))

      }
      if((active||r.state==='review'&&r.can_revise) && r.author && r.kind==='experience') {
        if(editing===r.id)actions.push(h(Editor,{previous:r,data,done:async()=>{edit('');await refresh()},cancel:()=>edit('')}))
        else actions.push(button('修订',()=>edit(r.id)))
        actions.push(button('撤回',()=>confirmAction('releases/'+r.id+'/withdraw',{digest:r.digest},'撤回后，依赖这份资料的经验需要重新核对。')))
      }
      if(read?.item.id===r.id){
        actions.push(h('div',{style:{whiteSpace:'pre-wrap',margin:'10px 0'}},read.text))
        if(read.sections.length>1) read.sections.forEach((section,i)=>actions.push(button('第 '+(i+1)+' 块',()=>open(r,section))))
        actions.push(h(Feedback,{key:r.id,source:{...r,...read}}))
        actions.push(h(Notes,{key:read.receipt,source:{...r,...read},sessionKey:r.model?sessionKey:null}))
        actions.push(button('关闭原文',()=>show(null)))
      }
      return card(r.id,r.title+' · v'+r.version,active?(r.model?'可由模型查阅':'仅内部阅读'):
        ({indexing:'索引中',queued:'等待加工',withdrawn:'已撤回',replaced:'已换版',ready:'待发布',review:'待核对',reconcile:'待对账'})[r.state]||'处理中',...actions)
    }
    return h('div',{className:'xz-wisdom',style:{padding:'14px 18px',lineHeight:1.6,fontSize:14,overflowY:'auto',height:'100%',overflowWrap:'anywhere'}},
      h('style',null,'.xz-wisdom summary{cursor:pointer;padding:6px 0}.xz-wisdom small{opacity:.8;font-size:12px}.xz-wisdom summary:hover,.xz-wisdom button:hover{color:light-dark(#106556,#8bd7c7)!important}.xz-wisdom details[open]>summary{font-weight:600}.xz-wisdom h4{margin:18px 0 8px}.xz-wisdom [role=status]:not(:empty){padding:8px 0}'),
      form&&h(ReviewForm,{entry:form,cancel:()=>ask(null),submit:()=>ask(null)}),
      h('div',{style:{...row,justifyContent:'space-between'}},h('strong',{style:{fontSize:16}},'组织智慧'),button('刷新',()=>{resetReview(n=>n+1);show(null);review(null);refresh()})),
      h('small',null,'直接提问即可。智能体可按权限查找依据，你也可以在这里查阅。'),
      h(Progress,{key:sessionKey,sessionKey}),h('div',{role:'status'},message),
      data&&!data.stale&&sessionKey&&h(ExperienceReview,{key:sessionKey+':'+reviewEpoch,sessionKey}),
      data&&h('div',null,h('div',{style:{margin:'12px 0 6px'}},
          h('small',null,'可查阅　'+((data.read_scopes||data.audiences).join('、')||'暂无授权范围')),
          h('small',null,data.audiences.length?'　·　可分享至 '+data.audiences.join('、'):'　·　仅可查阅，个人草稿不会分享给同事。')),
        data.capture?.available&&h('section',{style:{margin:'10px 0',padding:'12px 14px',borderRadius:12,
          background:'color-mix(in srgb,#279980 9%,transparent)'}},
          h('div',{style:{fontWeight:600}},data.capture.sharing?'复盘中 · 符合条件的经验自动分享至 '+data.capture.offer:data.capture.enabled?'自动整理中 · 只存我的私稿':'自动整理已关闭'),
          h('small',null,'仅整理开启后的本人文字和操作计数，不读附件或工具正文。未保留的私稿 30 天后清除。'),
          data.capture.enabled&&data.capture.offer&&h('details',null,
            h('summary',null,'自动分享设置'),
            h('p',null,'仅当前工作空间新增的脱敏实践，目标为 '+data.capture.offer+'，许可至 '+new Date(data.capture.share_until*1000).toLocaleDateString()+'。失败经验也可分享。偏好、约定与待验证内容私留。停止后已发布内容可逐条撤回。'),
            button(data.capture.sharing?'停止自动分享':'同意自动分享到 '+data.capture.offer,()=>confirmAction(
              'me/capture/settings',{generation:data.capture.generation,enabled:true,share_to:data.capture.sharing?'':data.capture.offer},
              data.capture.sharing?'停止分享新的经验？':'将新的脱敏经验自动分享给 '+data.capture.offer+'，允许获准的模型引用？'))),
          data.capture.enabled&&h('p',null,
            data.capture.quota_available?'': '今日自动整理额度不可用。仍可主动留稿。',
            data.capture.processing?'有 '+data.capture.processing+' 项已交给后台。':'',
            data.capture.incomplete?'有 '+data.capture.incomplete+' 项未成稿，可从原回答主动留稿。':'',
            data.capture.reconcile?'有待核对的回执，未自动重发。':''),
          button(data.capture.enabled?'关闭自动整理':'开启自动整理',async()=>{
            try{await write('me/capture/settings',{generation:data.capture.generation,enabled:!data.capture.enabled});await refresh()}
            catch(e){note(e.message)}
          })),
        h(Colleagues,{key:'board'+sessionKey}),sessionKey&&h(Balance,{sessionKey,key:'balance'+sessionKey}),
        data.publisher&&h('details',null,h('summary',null,'发布资料与制度'),...data.audiences.flatMap(a=>[upload('policies',null,a),upload('documents',null,a)])),
        !!data.improvements?.length&&h('section',null,h('h4',null,'需要留意的变化'),...data.improvements.map(i=>
          card(i.id,i.title+' v'+i.version,i.label+(i.detail?' · '+i.detail:''),
            button('核对修订',async()=>{
              if(!data.records.some(v=>v.id===i.key))await refresh({term:i.title,page:1,saved:false})
              edit(i.key)
            }),button('忽略建议',()=>confirmAction('improvements/'+i.id+'/decision',
            {choice:'ignored'},'确认忽略此建议？'))))),
        !!sources.length&&h('div',null,button(deriving?'整理中…':sources.length===1?'另建分支私稿':'融合 '+sources.length+' 条到私稿',derive),button('清空选择',()=>choose([]))),
        h('details',{open:privateOpen,onToggle:e=>expand(e.currentTarget.open)},h('summary',null,'我的私稿与建议 · '+data.drafts.length),...data.drafts.map(draft),
          !editing&&button('新建实践',()=>edit('create')),
          editing==='create'&&h(Editor,{data,done:async()=>{edit('');await refresh()},cancel:()=>edit('')})),
        h('details',null,h('summary',null,'我的长期偏好'),
          button('查看本机记忆',()=>loadLocal()),
          local&&h('div',null,h('small',null,'本人各项目记录。自动引用只限本项目，停止引用保留历史版本。'),
            ...local.items.map(r=>card('local'+r.id,'本机 · '+(r.scene||r.type),r.content,
              button('停止引用',()=>loadLocal(local.offset,r.id)))),
            !local.items.length&&'暂无本机记录',
            local.offset>0&&button('上一页',()=>loadLocal(local.offset-10)),
            local.hasMore&&button('下一页',()=>loadLocal(local.offset+10))),
          h('small',null,'本人已确认的跨项目偏好'),...(data.memory.length?data.memory.map(m=>card(m.id,'仅本人',m.text,
          button('遗忘',()=>confirmAction('me/memory/'+m.id+'/forget',{},'删除这条个人偏好？')))):['暂无已确认偏好'])),
        h('h4',null,'知识与经验'),h('input',{style:fieldStyle,placeholder:'搜索做法或条件','aria-label':'搜索知识与经验',value:term,onChange:e=>type(e.target.value),
          onKeyDown:e=>{if(e.key==='Enter'&&!e.nativeEvent?.isComposing)refresh({...filter,term,page:1})}}),
        button('查找',()=>refresh({...filter,term,page:1})),button(filter.saved?'查看全部':'我的收藏',()=>refresh({term,page:1,saved:!filter.saved})),
        h('small',null,'共 '+data.total+' 条'),...(data.records.length?data.records.map(record):[
          h('p',{key:'empty',style:{marginTop:10}},filter.term?'未找到相关资料，可以换个关键词。':filter.saved?'还没有收藏。':'当前范围还没有可查看的资料。')]),
        filter.page>1&&button('上一页',()=>refresh({...filter,page:filter.page-1})),
        data.total>25*filter.page&&button('下一页',()=>refresh({...filter,page:filter.page+1}))))
  }
  return {inject:['sidebarRightTabs','slots'],apply(ctx){
    ctx.slots.inject('conversation.chat.assistant-actions',()=>ctx.slots.register({
      name:'conversation.chat.assistant-actions',id:'xingzhou-sources',order:15,inject:sessionId=>({sessionKey:sessionId})
    },Answer))
    ctx.inject?.(['sidebarRight'],child=>child.slots.inject('conversation.hero.options',()=>child.slots.register(
      {name:'conversation.hero.options',id:'xz-wisdom-entry',order:36},()=>h('button',{
        type:'button',title:'打开组织智慧，管理我的私稿和分享设置',
        style:{fontSize:12,padding:'3px 6px',color:'inherit',whiteSpace:'nowrap',cursor:'pointer',opacity:.85,background:'transparent',border:0},
        onClick:e=>{e.stopPropagation();child.sidebarRight.openTab('xingzhou')}},'组织智慧'))))
    ctx.inject?.(['sidebarRight'],child=>child.slots.inject('conversation.session.header.utilities',()=>child.slots.register(
      {name:'conversation.session.header.utilities',id:'xz-review-entry',order:37,inject:sid=>({sid})},
      ({sid})=>sid?h('button',{type:'button','aria-label':'组织智慧',title:'查阅本会话的依据与经验',
        style:{fontSize:12,color:'inherit',cursor:'pointer',whiteSpace:'nowrap',background:'transparent',border:0,WebkitAppRegion:'no-drag'},
        onClick:e=>{e.stopPropagation();child.sidebarRight.openTab('xingzhou')}},'智慧'):null)))
    ctx.effect(()=>ctx.sidebarRightTabs.register({id,kind:'xingzhou',title,guide:[{id:'org',order:24,title,
      description:()=> '查阅依据、管理偏好与私稿'}]}),'xingzhou: right tab')
    ctx.effect(()=>ctx.slots.inject('sidebar.right.pane.tab',()=>ctx.slots.register({name:'sidebar.right.pane.tab',key:id,inject:sessionId=>({sessionKey:sessionId})},Panel)),'xingzhou: panel')
    ctx.effect(()=>ctx.slots.inject('sidebar.right.pane.tab.title',()=>ctx.slots.register({name:'sidebar.right.pane.tab.title',key:id},title)),'xingzhou: title')
  }}
},meta:()=>({})})
