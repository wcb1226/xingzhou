// Always package a prepared tree. The packaging step neither publishes nor signs by itself.
import {createRequire} from 'node:module'
import {copyFileSync,readFileSync,existsSync,writeFileSync,mkdirSync} from 'node:fs'
import {execFileSync} from 'node:child_process'
import {fileURLToPath} from 'node:url'
import {join,dirname,resolve} from 'node:path'
import assert from 'node:assert/strict'
const src=dirname(fileURLToPath(import.meta.url))
const lab=resolve(src,'../.lab/p127')
const from=createRequire(resolve(src,'../.lab/p119/builder/package.json'))
const app=join(lab,'app')
const exe=join(app,'Xingzhou.exe')
const cfg=JSON.parse(readFileSync(join(src,'package.json')))
const root=join(app,'resources/workbench')
const meta=JSON.parse(readFileSync(join(root,'release.json')))
assert.equal(meta.release_id,cfg.version)
assert.equal(readFileSync(join(app,'resources/app/main.js'),'utf8'),"import '../workbench/shell/main.js'\n")
assert(!existsSync(join(app,'resources/app/probe.mjs')))
process.env.ELECTRON_BUILDER_CACHE=resolve(src,'../.lab/p119/builder/bcache')
process.env.CSC_IDENTITY_AUTO_DISCOVERY='false'
const tool=from('./node_modules/app-builder-lib/out/toolsets/windows.js')
const icon=join(app,'resources/tray.ico')
if(process.argv.includes('--identity')){
  const rc=cfg.version.match(/^(\d+\.\d+\.\d+)-rc\.(\d+)$/)
  assert(rc,'expected an RC with a numeric Windows revision')
  const windowsVersion=rc[1]+'.'+rc[2]
  const sharp=createRequire(join(root,'package.json'))('sharp')
  const svg=readFileSync(join(src,'login.html'),'utf8').match(/<svg.*?<\/svg>/)[0].replace('<svg ','<svg xmlns="http://www.w3.org/2000/svg" ')
  const sizes=[16,24,32,48,64,128,256]
  const head=Buffer.alloc(6+sizes.length*16)
  head.writeUInt16LE(1,2);head.writeUInt16LE(sizes.length,4)
  let off=head.length
  const images=[]
  for(const [i,px] of sizes.entries()){
    const p=await sharp(Buffer.from(svg),{density:720}).resize(px).png().toBuffer()
    const at=6+i*16
    head[at]=head[at+1]=px%256
    head.writeUInt16LE(1,at+4);head.writeUInt16LE(32,at+6)
    head.writeUInt32LE(p.length,at+8);head.writeUInt32LE(off,at+12)
    images.push(p);off+=p.length
  }
  writeFileSync(icon,Buffer.concat([head,...images]))
  writeFileSync(join(app,'resources/icon.png'),images.at(-1))
  const {x64}=await tool.getRceditBundle()
  copyFileSync(from.resolve('./node_modules/electron/dist/electron.exe'),exe)
  execFileSync(x64,[exe,'--set-icon',icon,'--set-version-string','FileDescription','星舟工作台',
    '--set-version-string','ProductName','星舟','--set-version-string','OriginalFilename','Xingzhou.exe',
    '--set-version-string','CompanyName','Xingzhou','--set-file-version',windowsVersion,'--set-product-version',windowsVersion],{windowsHide:true})
  console.log('Xingzhou Windows identity ready')
}else{
  assert(!meta.source_dirty)
  const out=join(lab,'release')
  mkdirSync(out,{recursive:true})
  const filename='Xingzhou-Setup-'+cfg.version+'-x64.exe'
  assert(!existsSync(join(out,filename)),'do not overwrite an existing installer')
  const {build,Platform,Arch}=from('electron-builder')
  await build({projectDir:src,prepackaged:app,publish:'never',targets:Platform.WINDOWS.createTarget(['nsis'],Arch.x64),
    config:{appId:'cn.xingzhou.teamdesk',productName:'Xingzhou',executableName:'Xingzhou',
      electronVersion:'44.11.5',directories:{output:out},npmRebuild:false,compression:'normal',
      publish:null,win:{target:'nsis',icon,signAndEditExecutable:false},
      nsis:{artifactName:filename,oneClick:true,perMachine:false,allowElevation:false,createDesktopShortcut:true,
        createStartMenuShortcut:true,shortcutName:'星舟',runAfterFinish:false,deleteAppDataOnUninstall:false,
        differentialPackage:true,installerIcon:icon,uninstallerIcon:icon,uninstallDisplayName:'星舟工作台'}}})
  assert(existsSync(join(out,filename)))
}
