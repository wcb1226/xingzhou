// Main process only. No site URL, device identity or upstream credential from the renderer.
import {app, BrowserWindow, ipcMain, session, dialog} from 'electron'
import {readFileSync, existsSync, mkdirSync, mkdtempSync, lstatSync} from 'node:fs'
import {join} from 'node:path'
import {fileURLToPath} from 'node:url'
import updater from 'electron-updater'
import {prepareWorkspace} from '../launch.mjs'
import {validateSite, validateFeed, acquire} from './site.mjs'

export const allowRemoteReports=false
const settings=join(process.env.ProgramData,'Xingzhou')
const data=join(process.env.LOCALAPPDATA,'Xingzhou')
const beside=file=>fileURLToPath(new URL(file,import.meta.url))
const release=JSON.parse(readFileSync(beside('../release.json'))).release_id
let handle,login,heart,ending
let managedUpdates=false
const profile=join(data,'desktop')
mkdirSync(profile,{recursive:true})
app.setPath('userData',profile)
// Chromium storage must not be inherited by a different employee after a crash or switch.
const transient=mkdtempSync(join(app.getPath('temp'),'xz-chromium-'))
app.setPath('sessionData',transient)
app.setAppUserModelId('cn.xingzhou.teamdesk')
app.commandLine.appendSwitch('disable-background-networking')
app.commandLine.appendSwitch('disable-http-cache')
export const updateEnabled=()=>managedUpdates
export function focusLogin(){
  if(!login||login.isDestroyed()||!login.isVisible())return false
  if(login.isMinimized())login.restore()
  login.focus()
  return true
}
function read(path){
  if(lstatSync(path).isSymbolicLink())throw Error('managed file')
  return JSON.parse(readFileSync(path,'utf8'))
}
function configureUpdates(server){
  const path=join(settings,'desktop-update.yml')
  if(!app.isPackaged||!existsSync(path))return
  try{
    validateFeed(read(path),server)
    // Validate every redirected metadata, blockmap and installer URL, not only the first feed.
    session.fromPartition('electron-updater',{cache:false}).webRequest.onBeforeRequest((req,decide)=>{
      let allow=false
      try{
        const url=new URL(req.url)
        allow=url.origin===server&&url.pathname.startsWith('/desktop/win-x64/')&&!url.username&&!url.password
      }catch{}
      decide({cancel:!allow})
    })
    updater.autoUpdater.updateConfigPath=path
    managedUpdates=true
  }catch{console.warn('Xingzhou managed updates unavailable')}
}
export function endSession(){
  clearInterval(heart)
  return ending??=Promise.allSettled([handle?.close(),session.defaultSession.clearData()])
}
export async function signIn(expire){
  const form=beside('./login.html')
  // IT probe runs the real preload and login page hidden. Never load a managed site or sign in.
  const check=process.argv.includes('--xz-check-sandbox')
  let site,handshake=false
  if(!check)try{
    site=validateSite(read(join(settings,'workstation.json')))
    configureUpdates(site.server)
  }catch{}
  login=new BrowserWindow({width:430,height:625,minWidth:430,minHeight:560,show:false,resizable:true,useContentSize:true,autoHideMenuBar:true,
    title:'登录星舟',backgroundColor:'#fafbf9',icon:join(process.resourcesPath,'icon.png'),
    webPreferences:{contextIsolation:true,nodeIntegration:false,sandbox:true,devTools:false,
      partition:'xz-login',preload:beside('./login-preload.cjs')}})
  login.removeMenu()
  login.webContents.setWindowOpenHandler(()=>({action:'deny'}))
  login.webContents.on('will-navigate',e=>e.preventDefault())
  let busy=false
  const access=new Promise(resolve=>{
    login.once('closed',()=>{if(!handle)resolve(null)})
    ipcMain.handle('xz-login',async(e,name,password,memory)=>{
      if(e.sender!==login.webContents||e.senderFrame!==login.webContents.mainFrame||busy||handle)return 'busy'
      if(check){handshake=true;return 'site'}
      if(!site)return 'site'
      if(!name||!password)return 'ready'
      busy=true
      let grant
      try{
        grant=await acquire(site,release,name,password,memory)
        password=''
        if(memory===true&&!(grant.ticket.memoryUntil>Date.now()/1000)){
          await grant.close()
          return 'memory'
        }
        const prepared=await prepareWorkspace({...grant.ticket,memory:memory===true,directory:join(data,'spaces','workspace-v3'),
          gateway:site.server,organization:site.server,crew:site.crew!==false},true)
        if(login.isDestroyed()){await grant.close();return 'closed'}
        handle=grant
        const env={...prepared.env,XZ_DESKTOP_PATCH:prepared.patch}
        process.env.DSH_HOME=env.DSH_HOME
        process.env.DSH_AGENTS_HOME=env.DSH_AGENTS_HOME
        for(const field of ['XZ_MEMORY_UNTIL','DSH_REFERENCE_SESSION_COLLECTOR_DIR']){
          if(env[field])process.env[field]=env[field]
          else delete process.env[field]
        }
        login.hide()
        let renewing=false,warned=false
        const notice=()=>{
          if(warned||ending)return
          warned=true
          void dialog.showMessageBox({type:'info',title:'星舟 · 引用权限已变化',
            message:'旧会话的模型调用已暂停。私人文件和不含协作引用的工作记录仍可保存。',
            detail:'请先保存工作，再退出并重新登录进入干净会话。工作目录不变，旧会话已隔离。',buttons:['知道了']}).catch(()=>{})
        }
        heart=setInterval(async()=>{
          if(renewing||ending)return
          renewing=true
          try{if(!await handle.renew(notice)&&!ending)expire()}
          finally{renewing=false}
        },240000)
        resolve(env)
        return 'ok'
      }catch(error){
        await grant?.close()
        return error.message==='version'?'version':grant?'environment':error.message==='denied'?'denied':'network'
      }finally{busy=false}
    })
  })
  if(check){
    // A generic zero exit can be an existing instance. Only 73 certifies this probe.
    const timer=setTimeout(()=>app.exit(74),12000)
    try{
      await login.loadFile(form)
      const pid=login.webContents.getOSProcessId()
      const isolated=app.getAppMetrics().some(m=>m.pid===pid&&m.sandboxed===true)
      clearTimeout(timer)
      app.exit(isolated&&handshake?73:75)
    }catch{app.exit(76)}
    return null
  }
  await login.loadFile(form)
  login.show()
  const env=await access
  ipcMain.removeHandler('xz-login')
  return env
}
export function finishLogin(){
  if(login&&!login.isDestroyed())login.destroy()
  login=undefined
}
