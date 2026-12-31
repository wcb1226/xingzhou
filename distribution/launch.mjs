import {existsSync,lstatSync,mkdirSync,writeFileSync,readFileSync,mkdtempSync,cpSync} from 'node:fs'
import {fileURLToPath,pathToFileURL} from 'node:url'
import {join,dirname,isAbsolute,basename} from 'node:path'
import {createHash} from 'node:crypto'
import {spawn} from 'node:child_process'
import {once} from 'node:events'
import {setTimeout as sleep} from 'node:timers/promises'

const root=fileURLToPath(new URL('.',import.meta.url))
const cli=join(root,'node_modules','@deepseek-ai','dsh')
const hash=value=>createHash('sha256').update(value).digest('hex')
const system=process.env.SystemRoot??'C:\\Windows'

export function profile(gateway,enabled,fileRisk={},crew=true,desktop=false) {
  const baseURL = new URL(gateway)
  if(baseURL.origin!==gateway||!(baseURL.protocol==='https:'||(baseURL.hostname==='127.0.0.1'&&baseURL.protocol==='http:'&&baseURL.port))) throw Error('模型出口必须由受管终端提供。')
  const rows=[{id:'llm-deepseek',config:{baseURL:baseURL.origin+'/anthropic',apiKeyEnv:'DEEPSEEK_API_KEY'}}]
  // The packaged desktop tool supports an in-place, read-only runtime.
  // The official Web entry is desktop-gated and has a per-user copy destination.
  const source=join(root,'primary-runtime')
  const spec=JSON.parse(readFileSync(join(root,'office-runtime.json'),'utf8'))
  const runtime=JSON.parse(readFileSync(join(source,'runtime.json'),'utf8'))
  if(JSON.stringify(runtime)!==JSON.stringify(spec.manifest)||runtime.platform!==process.platform||runtime.arch!==process.arch)
    throw Error('办公运行环境与本版不匹配，请检查终端安装')
  if(desktop){
    // Keep DSH's own desktop tool and office defaults. Reuse the packaged, read-only payload.
    rows.push({id:'workspace-dependencies',config:{source}},
      {id:'desktop-product-telemetry',disabled:true},{id:'remote-config',disabled:true})
  }else rows.push({id:'workspace-dependencies',disabled:true},
    {insert:[{id:'xz-primary-runtime',name:'@deepseek-ai/dsh-tool-workspace-dependencies',config:{source}}]},
    {id:'skill-office',config:{pythonEnvironment:'workspace-dependencies'}})
  const api=baseURL.origin+'/v1/tools'
  rows.push({id:'web-deepseek-api',config:{searchBaseURL:api,fetchBaseURL:api,
    searchApiKeyEnv:'DEEPSEEK_API_KEY',fetchApiKeyEnv:'DEEPSEEK_API_KEY',sendOriginalQuestion:false}},
    {id:'web-search-deepseek',config:{model:'deepseek-flash',baseURL:baseURL.origin+'/anthropic/v1'}})
  // Host diagnostics are optional. Do not export the deployment's package inventory.
  rows.push({id:'plugin-package-inventory-deepseek',config:{enabled:false}})
  // The optional maintainer context includes the installation path and private Web GUI origin.
  // Keep the official working-directory context, skill discovery and tool pipeline intact.
  rows.push({id:'harness-dev-context',disabled:true})
  rows.push({insert:[{id:'xingzhou-request-purpose',name:pathToFileURL(join(root,'extensions','xingzhou','purpose.mjs')).href}]})
  for(const id of ['dsh-copy-path','dsh-table-copy']){
    rows.push({insert:[{id,name:pathToFileURL(join(root,'extensions','office',id,'index.js')).href}]})
  }
  if(fileRisk?.enabled!==false)rows.push({insert:[{id:'xingzhou-file-risk',name:pathToFileURL(join(root,'extensions','file-risk','index.mjs')).href}]})
  if(enabled&&crew) {
    // Occupy the branding seats, without replacing the official sidebar or editor.
    rows.push({id:'ui-brand-official',disabled:true})
    rows.push({insert:[{id:'xingzhou-crew',name:pathToFileURL(join(root,'extensions','crew','index.mjs')).href}]})
  }
  if(enabled)rows.push({insert:[{id:'xingzhou-organization',name:pathToFileURL(join(root,'extensions','xingzhou','index.js')).href}]})
  return rows
}

// Use DSH's registry, including its own selectedDefault and per-session selection.
// Load the locked bundle on this machine, not a frozen list of tools from our repo.
export async function officePatch(rows) {
  const {parseDocument}=await import('yaml')
  const modules=join(root,'node_modules','@deepseek-ai')
  const file=join(modules,'dsh-web-app','presets','standard.patch.yml')
  const preset=parseDocument(readFileSync(file,'utf8'),{logLevel:'silent'})
  const entry=preset.getIn([0,'insert',0])
  const config=entry?.get('config')
  const plugins=config?.get('plugins')?.items??[]
  const persona=plugins.find(p=>p.get('id')==='persona')
  const skills=plugins.find(p=>p.get('id')==='skill-filesystem')
  const dirs=['config','customSkillDirs']
  const folder=join(modules,'dsh-agent-preset','skills')
  if(preset.errors.length || preset.contents?.items?.length!==1 || entry?.get('id')!=='preset-standard'
      || config?.get('id')!=='standard' || !persona?.getIn(['config','prefix'])
      || !skills?.getIn([...dirs,0])?.includes('createRequire(baseUrl)') || !lstatSync(folder).isDirectory())
    throw Error('DSH 预设结构已变化，需核对发行依赖。')
  // The extra patch lives outside node_modules. Resolve only the bundle-relative
  // skill location here. Preserve Cordis !!js conditions and all plugin options.
  skills.setIn([...dirs,0],preset.createNode(folder))
  // DSH reads the release-managed methods directly. The member's home remains theirs.
  skills.addIn(dirs,preset.createNode(join(root,'office-skills')))
  entry.set('id','preset-xingzhou-office')
  config.set('id','xingzhou-office')
  config.set('name','通用办公')
  config.set('description','撰写文稿、分析资料、查证与交付，保留标准模式工具')
  config.set('order',0)
  persona.setIn(['config','prefix'],'你是通用办公智能体，由 {{model}} 驱动。以用户这次需要的交付物为准。区分文字处理、事实核实、建议和实际操作。所给内容足够时直接交付，撰写建议不等于执行。项目约定限于所在项目，个人偏好可由本次要求调整。需要核实时，想清哪些信息会改变结论，沿相关附件、项目文件、出处或反例追查。依据的版本和段落相同不算新证据。按缺口判断新线索能否改变交付，区分查不到、范围不足和服务故障。证据足够时完成任务。缺少关键依据且没有可追线索时，说明能确认的部分和需要补充的材料。长任务有实质进展时简述进度。保留文件处理、分析、编程和工具能力。')
  return rows.map(row=>'- '+JSON.stringify(row)).join('\n')+'\n'+preset.toString({lineWidth:0})
}

// The command line may register the extra preset, but must not override
// agent-preset-registry. DSH refuses live edits when a higher layer owns it.
const officeDefault={id:'agent-preset-registry',config:{selectedDefault:'xingzhou-office'}}
export function seedOffice(home,desktop=false) {
  let folder=home
  for(const segment of ['profiles',desktop?'desktop':'web']){
    folder=join(folder,segment)
    mkdirSync(folder,{recursive:true})
    if(lstatSync(folder).isSymbolicLink())throw Error('受管配置目录不可重定向。')
  }
  try{
    writeFileSync(join(folder,'cordis.patch.yml'),JSON.stringify([officeDefault]),{flag:'wx'})
    return true
  }catch(e){
    if(e.code==='EEXIST')return false
    throw e
  }
}

// Reuse only typed DSH appearance settings. No shared home, profile, user text,
// plugin code, history, tool output, project path or attachment across grants.
export async function seedAppearance(directory,from,to,desktop=false) {
  if(!from||from===to||![from,to].every(k=>/^[0-9a-f]{32}$/.test(k)))return false
  const suffix=['dsh','profiles',desktop?'desktop':'web','cordis.patch.yml']
  try {
    let path=directory
    for(const segment of [from,...suffix]){
      path=join(path,segment)
      if(lstatSync(path).isSymbolicLink())return false
    }
    if(!lstatSync(path).isFile()||lstatSync(path).size>524288)return false
    const {parse}=await import('yaml')
    const entries=parse(readFileSync(path,'utf8'),{maxAliasCount:0,logLevel:'silent'})
    if(!Array.isArray(entries))return false
    const config={}
    for(const row of entries){
      if(row?.id!=='ui-theme'||!row.config||row.disabled)continue
      if(['light','dark','system'].includes(row.config.preference))config.preference=row.config.preference
      for(const [field,max] of [['fontSize',22],['codeFontSize',16],['terminalFontSize',20]]){
        const n=row.config[field]
        if(Number.isInteger(n)&&n>=10&&n<=max)config[field]=n
      }
    }
    if(!Object.keys(config).length)return false
    let dest=directory
    for(const segment of [to,...suffix.slice(0,-1)]){
      dest=join(dest,segment)
      mkdirSync(dest,{recursive:true})
      if(lstatSync(dest).isSymbolicLink())return false
    }
    writeFileSync(join(dest,suffix.at(-1)),JSON.stringify([{id:'ui-theme',config},officeDefault]),{flag:'wx'})
    return true
  } catch {return false}
}

export async function prepareWorkspace({directory,appearanceFrom,workspace,domain,subject,epoch,spaceKey,scopeStamp,model,organization,panel,mcp,observer,capture,captureEnabled,memory=false,memoryUntil=0,gateway,fileRisk={},crew=true},desktop=false) {
  const meta=JSON.parse(readFileSync(join(root,'release.json')))
  for (const [file,expected] of Object.entries(meta.files)) {
    if(hash(readFileSync(join(root,file)))!==expected) throw Error('发行文件已变化，请重新构建。')
  }
  if(!model||!subject||!workspace||!Number.isInteger(epoch)||!['org','personal'].includes(domain))throw Error('缺少受管会话。')
  const enabled=domain==='org'
  if(enabled&&(!mcp||!observer||!panel||!scopeStamp||
    !(organization===gateway||(/^http:\/\/127\.0\.0\.1:\d+$/.test(organization)&&gateway.startsWith('http://127.0.0.1:')))))throw Error('缺少组织连接。')
  if(!/^[a-f0-9]{32}$/.test(spaceKey)) throw Error('工作空间未签发。')
  const space=join(directory,spaceKey)
  mkdirSync(space,{recursive:true})
  if(lstatSync(space).isSymbolicLink()||lstatSync(directory).isSymbolicLink())throw Error('工作空间不可重定向。')
  const run=mkdtempSync(join(space,'run-'))
  const env={}
  for(const k of ['SystemRoot','WINDIR','ComSpec','PATHEXT','ProgramFiles','ProgramFiles(x86)','ProgramData','OS','SystemDrive','PROCESSOR_ARCHITECTURE','NUMBER_OF_PROCESSORS']){
    if(process.env[k]) env[k]=process.env[k]
  }
  for (const [key,place] of Object.entries({HOME:'user',USERPROFILE:'user',APPDATA:'app',LOCALAPPDATA:'local',
    TEMP:'tmp',TMP:'tmp',DSH_HOME:'dsh',DSH_AGENTS_HOME:'agents',XDG_CONFIG_HOME:'config',XDG_CACHE_HOME:'cache'})){
    env[key]=join(space,place)
    mkdirSync(env[key],{recursive:true})
    if(lstatSync(env[key]).isSymbolicLink())throw Error('成员目录不可重定向。')
  }
  if(enabled&&appearanceFrom)await seedAppearance(directory,appearanceFrom,spaceKey,desktop)
  const rows=profile(gateway,enabled,fileRisk,crew,desktop)
  if(enabled&&memory===true&&Number.isSafeInteger(memoryUntil)&&memoryUntil>Date.now()/1000){
    env.XZ_MEMORY_UNTIL=String(memoryUntil)
    env.DSH_REFERENCE_SESSION_COLLECTOR_DIR=join(env.DSH_HOME,'prime-index')
    rows.push({insert:[{id:'xz-prime',name:pathToFileURL(join(root,'extensions','prime','index.mjs')).href}]})
  }
  if(fileRisk?.enabled!==false){
    env.XZ_RISK_PYTHON=desktop?join(root,'primary-runtime','dependencies','python','python.exe'):(process.env.XZ_RISK_PYTHON??'')
    env.XZ_RISK_CONFIG=JSON.stringify(fileRisk)
  }
  const patch=join(run,'profile.patch.yml')
  const documentsDirectory=join(env.USERPROFILE,'Documents')
  rows.push({id:'workspace-controller',config:{documentsDirectory}})
  mkdirSync(documentsDirectory,{recursive:true})
  seedOffice(env.DSH_HOME,desktop)
  writeFileSync(patch,await officePatch(rows),{flag:"wx"})
  cpSync(join(root,'skills'),join(env.DSH_AGENTS_HOME,'skills'),{recursive:true,force:false})
  // Both the native dependency tool and shell scripts see the same official Python.
  const source=join(root,'primary-runtime')
  env.DSH_PRIMARY_RUNTIME=source
  env.PYTHONDONTWRITEBYTECODE='1'
  env.MPLCONFIGDIR=join(env.XDG_CACHE_HOME,'matplotlib')
  const officePaths=[join(source,'dependencies','python'),join(source,'dependencies','python','Scripts')]
  const shell=process.env.XZ_OFFICE_PWSH
  if(shell && isAbsolute(shell) && /^pwsh\.exe$/i.test(basename(shell)) && lstatSync(shell).isFile())officePaths.push(dirname(shell))
  Object.assign(env,{NODE_USE_SYSTEM_CA:'1',DSH_TELEMETRY_DISABLED:'1',LANG:'zh_CN.UTF-8',NO_PROXY:'127.0.0.1,localhost',
    PATH:[join(source,'dependencies','node','bin'),dirname(process.execPath),...officePaths,join(system,'System32'),system,join(system,'System32','WindowsPowerShell','v1.0'),join(system,'System32','Wbem')].join(';'),
    DEEPSEEK_API_KEY:model,DEEPSEEK_BASE_URL:gateway+'/anthropic',DEEPSEEK_SEARCH_BASE_URL:gateway+'/anthropic/v1'})
  if(enabled&&capture&&captureEnabled)env.XZ_CAPTURE=capture
  if(enabled)Object.assign(env,{XZ_CREW:crew?"1":"0",XZ_OBSERVER:observer,XZ_PANEL:panel,XZ_MCP:mcp,XZ_ORGANIZATION:organization})
  if(JSON.parse(readFileSync(join(cli,'package.json'))).version!==meta.dsh)throw Error('官方 DSH 版本不匹配。')
  return {patch,env,space,run}
}

export async function launch(ticket) {
  const {patch,env,space,run}=await prepareWorkspace(ticket)
  const child=spawn(process.execPath,[join(cli,'lib','bin.js'),'--profile','web','--patch',patch,
    '--host','127.0.0.1','--port','0','--no-open'],{cwd:run,windowsHide:true,env,stdio:['ignore','pipe','pipe']})
  const close=async()=>{
    if(!child.pid||child.exitCode!==null||child.signalCode!==null)return
    const exit=once(child,'exit').catch(()=>{})
    child.kill()
    await Promise.race([exit,sleep(3000,undefined,{ref:false})])
  }
  const status={failures:[]}
  let timer
  try {
    const address=await new Promise((resolve,reject)=>{
      timer=setTimeout(()=>reject(Error('DSH 接入超时')),60000)
      let buffer=''
      for(const stream of [child.stdout,child.stderr]){
        stream.setEncoding('utf8')
        stream.on('data',text=>{
          buffer=(buffer+text).slice(-10000)
          for(const line of text.split('\n'))if(/error|fail|xingzhou|warn/i.test(line))
            status.failures.push(line.replace(/https?:\S+|[\w-]{22,}/g,'…').slice(0,210))
          if(status.failures.length>6)status.failures.splice(0,status.failures.length-6)
          const m=buffer.match(/http:\/\/127\.0\.0\.1:\d+\/[^\s\x1b]+(?=[\s\x1b])/)
          if(m)resolve(m[0])
        })
      }
      child.once('error',reject)
      child.once('exit',()=>reject(Error('宿主未就绪 '+status.failures.slice(-6).join(' '))))
    })
    return {address,close,status,space,child}
  }catch(e){await close();throw e}
  finally{clearTimeout(timer)}
}

// Managed supervisor uses anonymous pipes. Never place startup tickets in argv, disk or logs.
if(process.argv[1] && pathToFileURL(process.argv[1]).href===import.meta.url){
  const lines=(await import('node:readline')).createInterface({input:process.stdin})
  const it=lines[Symbol.asyncIterator]()
  const handle=await launch(JSON.parse((await it.next()).value))
  process.stdout.write(JSON.stringify({address:handle.address})+'\n')
  try{await Promise.race([it.next(),once(handle.child,'exit')])}finally{lines.close();await handle.close()}
}
