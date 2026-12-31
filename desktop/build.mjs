// Rebuild a pinned DSH shell in an isolated tree. Never patch the upstream checkout or an installed client.
import {readFileSync as read,writeFileSync,cpSync,mkdirSync,existsSync,readdirSync,copyFileSync} from 'node:fs'
import {join,dirname,resolve} from 'node:path'
import {pathToFileURL,fileURLToPath} from 'node:url'
import {execFileSync} from 'node:child_process'
import assert from 'node:assert/strict'
const own=dirname(fileURLToPath(import.meta.url)), repo=dirname(own), lab=join(repo,'.lab/p127')
const tools=join(repo,'.lab/p119')
const u=join(tools,'upstream'), d=join(u,'apps/desktop'), b=join(tools,'builder/node_modules')
const {build}=await import(pathToFileURL(join(b,'esbuild/lib/main.js')))
const app=join(lab,'app'), resources=join(app,'resources'), home=join(resources,'app')
const root=join(resources,'workbench'), shell=join(root,'shell'), modules=join(root,'node_modules')
const version=JSON.parse(read(join(own,'package.json'))).version
const src=p=>read(p,'utf8').replaceAll('\r\n','\n')
function put(file,text){mkdirSync(dirname(file),{recursive:true});writeFileSync(file,text)}
const json=(p,v)=>put(p,JSON.stringify(v,null,2)+'\n')
const commit='a27af8b2726eccfcbdbffc1c79b5100248bb81bc'
const git=(...args)=>execFileSync('git',args,{cwd:u,windowsHide:true,encoding:'utf8'}).trim()
assert.equal(git('rev-parse','HEAD'),commit)
assert.equal(git('status','--porcelain','--untracked-files=no'),'')
const meta=JSON.parse(read(join(root,'release.json')))
assert.equal(meta.release_id,version)
assert.equal(meta.dsh_build,commit)
assert.equal(meta.role,'terminal')
const copy=(from,to)=>cpSync(from,to,{recursive:true})
const dist=join(b,'electron/dist')
assert.equal(src(join(dist,'version')).trim(),'44.11.5')
if(!existsSync(join(app,'Xingzhou.exe'))){
  for(const f of readdirSync(dist)){
    if(f==='resources')continue
    copy(join(dist,f),join(app,f==='electron.exe'?'Xingzhou.exe':f))
  }
  copy(join(dist,'resources/default_app.asar'),join(lab,'electron-default.asar'))
}
json(join(home,'package.json'),{name:'xingzhou-teamdesk',productName:'星舟',version,
  type:'module',main:'main.js',dshDesktopUpdateChannel:'stable'})
put(join(home,'main.js'),"import '../workbench/shell/main.js'\n")
for(const f of ['package.json','package-lock.json','session.mjs','site.mjs','login-preload.cjs','login.js','login.html'])copy(join(own,f),join(shell,f))
copy(join(d,'renderer'),join(home,'renderer'))
copy(join(d,'lib/native/win32-x64'),join(home,'lib/native/win32-x64'))
if(!existsSync(join(resources,'icon.png')))copy(join(d,'resources/icon-windows.png'),join(resources,'icon.png'))
if(!existsSync(join(resources,'tray.ico')))copy(join(d,'resources/tray-windows.ico'),join(resources,'tray.ico'))
copy(join(u,'LICENSE'),join(home,'DSH-LICENSE'))
for(const f of ['design-platform.css','brand-font.css','montserrat-regular.woff2','montserrat-light.woff2','montserrat-medium.woff2','Montserrat-OFL.txt']){
  copy(join(u,'packages/client/ui-theme/src/styles',f),join(home,'lib/welcome',f))
}
const opts={bundle:true,platform:'node',target:'es2024',format:'esm',nodePaths:[modules,join(shell,'node_modules')],logLevel:'error',
  packages:'external',define:{'process.env.DSH_CLIENT_VERSION':JSON.stringify(meta.dsh)}}
function replaceOnce(text,find,value){
  assert.equal(text.split(find).length,2,'Desktop seam changed: '+find)
  return text.replace(find,()=>value)
}
// The original main module owns process IPC, windows, protocol, tray, single-instance, and update/quit task handling.
function integrated(){
  let s=src(join(d,'src/main.ts'))
  const patch=(a,v)=>{s=replaceOnce(s,a,v)}
  s="import * as xz from './session.mjs'\n"+s
  patch('async function main(): Promise<void> {',[
    'async function main(): Promise<void> {',
    '  const managed=await xz.signIn(()=>{ skipQuitConfirmation=true; app.quit() })',
    '  if(!managed){app.quit();return}',
    '  app.on("will-quit",()=>{void xz.endSession()})',
  ].join('\n'))
  patch('const paths = resolveDesktopPaths()','const paths = resolveDesktopPaths(managed.DSH_HOME)')
  patch('readDesktopLoginShellEnvironment(process.env,','readDesktopLoginShellEnvironment(managed,')
  patch("join(app.getAppPath(), 'dsh')","join(process.resourcesPath, 'workbench')")
  patch("join(process.resourcesPath, 'runtime', 'bin')","join(process.resourcesPath, 'workbench', 'primary-runtime','dependencies','node','bin')")
  s=s.replaceAll("join(process.resourcesPath, 'runtime', 'primary-runtime'", "join(process.resourcesPath, 'workbench', 'primary-runtime'")
  patch("join(process.resourcesPath, 'app.asar.unpacked')","app.getAppPath()")
  patch("} else if (app.isPackaged || process.env.DSH_DESKTOP_DEV_APP === '1') app.setAsDefaultProtocolClient('dsh')","}")
  patch("...process.platform === 'darwin' || process.platform === 'win32'\n      || (process.platform === 'linux'","...process.platform === 'darwin'\n      || (process.platform === 'linux'")
  patch("applicationName: 'DeepSeek Harness'","applicationName: '星舟 · DSH'")
  patch('  if (policyConfig !== undefined) {', "  if(policyConfig===undefined)ipcMain.handle('dsh-desktop:mandatory-status',event=>{assertDesktopSender(event,['app']);return {policy:{blocking:false,checking:false}}})\n  if (policyConfig !== undefined) {")
  patch('    return welcomeBackend.read()','    return {...await welcomeBackend.read(),hasApiKey:true}')
  patch('  mainWindow = createMainWindow()\n  if (typeof manifest','  mainWindow = createMainWindow()\n  xz.finishLogin()\n  if (typeof manifest')
  patch('const ownsDesktopInstance = claimDesktopSingleInstance(app, (data) => {','const ownsDesktopInstance = claimDesktopSingleInstance(app, (data) => {\n  if(xz.focusLogin())return')
  patch('    undefined, undefined, undefined,\n    (success, reason)','    undefined, xz.updateEnabled, undefined,\n    (success, reason)')
  patch('        shellInstallerOwnsQuit = true','        await xz.endSession()\n        shellInstallerOwnsQuit = true')
  patch('void Promise.all([stopOperationReports(), Promise.resolve(mandatoryPolicy','void Promise.all([xz.endSession(), stopOperationReports(), Promise.resolve(mandatoryPolicy')
  patch('if (path !== undefined && operationReportJob === undefined','if (path !== undefined && xz.allowRemoteReports && operationReportJob === undefined')
  patch('analyticsEnabled = await welcomeBackend.analyticsEnabled().catch(() => false)','analyticsEnabled = false')
  patch('(enabled) => { analyticsEnabled = enabled }','(enabled) => { analyticsEnabled = enabled && xz.allowRemoteReports }')
  const boot="  ipcMain.handle(DESKTOP_IPC.boot, async (event) => {"
  patch(boot,src(join(own,'panel.ts'))+'\n'+boot)
  return s
}
const shellBuild={name:'xz-desktop',setup(api){
  api.onResolve({filter:/^\.\/session\.mjs$/},a=>({path:a.path,external:true}))
  api.onLoad({filter:/[\\/]desktop[\\/]src[\\/]locale\.ts$/},a=>({contents:src(a.path).replace(/(aboutProduct|openApplication|quitApplication|aboutMenu): [^\n]+/g,l=>l.replaceAll('DeepSeek Harness','星舟')),loader:'ts'}))
}}
const host=join(u,'apps/desktop-host')
for(const [folder,entries] of [['packages/host/authentication-desktop',['index']],['packages/util/file-drag',['index']],['packages/boot/remote-config',['index']],['apps/desktop-host',['cli','index']]]){
  const p=join(u,folder),manifest=JSON.parse(read(join(p,'package.json'))),out=join(modules,manifest.name)
  json(join(out,'package.json'),manifest)
  if(manifest.name.endsWith('/dsh-util-file-drag'))copy(join(b,'mime'),join(out,'node_modules/mime'))
  for(const leaf of ['locale','cordis.patch.yml'])if(existsSync(join(p,leaf)))copy(join(p,leaf),join(out,leaf))
  for(const entry of entries){
    const input=join(p,'src',entry+'.ts')
    let contents=src(input)
    if(p===host&&entry==='index')contents=replaceOnce(contents,'patchFiles: [],',"patchFiles: [process.env.XZ_DESKTOP_PATCH],")
    await build({...opts,stdin:{contents,resolveDir:dirname(input),loader:'ts'},outfile:join(out,'lib',entry+'.js')})
  }
}
await build({...opts,plugins:[shellBuild],stdin:{contents:integrated(),loader:'ts',resolveDir:join(d,'src')},outfile:join(shell,'main.js')})
for(const name of ['preload-app','preload-welcome','preload-platform-account','preload-mandatory','preload-update-dialog','operation-report-worker','command-manager-entry']){
  const preload=name.startsWith('preload')
  const out=join(shell,name+(preload?'.cjs':'.js'))
  const source=join(d,'src',name+'.ts')
  const marker='  installWorkspaceCaption()'
  const contents=name!=='preload-app'?src(source):replaceOnce(src(source),marker,marker+"\n  contextBridge.exposeInMainWorld('__XZ_POST__',(route,text)=>ipcRenderer.invoke('xz:panel',route,text))")
  await build({...opts,stdin:{contents,resolveDir:dirname(source),loader:'ts'},format:preload?'cjs':'esm',
    packages:preload?'bundle':'external',external:['electron'],outfile:out})
  if(preload)copy(out,join(home,'lib',name+'.cjs'))
}
await build({...opts,entryPoints:[join(d,'src/runtime-tree.ts')],outfile:join(lab,'builder/runtime-tree.mjs')})
if(process.argv.includes('--inventory')||!existsSync(join(root,'desktop-runtime.json'))){
  const {writeDesktopRuntimeAsync,writeDesktopRuntime}=await import(pathToFileURL(join(lab,'builder/runtime-tree.mjs')))
  const shared=readdirSync(join(modules,'@deepseek-ai')).map(n=>'@deepseek-ai/'+n)
  const record=await (writeDesktopRuntimeAsync??writeDesktopRuntime)(root,{schemaVersion:1,version:meta.dsh,hostProtocolVersion:5,
    nodeVersion:'24.22.3',pnpmVersion:'11.28.5'},shared,{platform:'win32',arch:'x64'})
  console.log('DSH runtime',record.files.length,shared.length)
}
console.log('Xingzhou Windows x64',version,meta.dsh,meta.source_inventory)
