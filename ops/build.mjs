// Positive file list only. Run from source; artifact has no checkout or old-engine dependency.
import {cpSync,existsSync,readFileSync,writeFileSync,mkdirSync,readdirSync} from 'node:fs'
import {resolve,join,relative} from 'node:path'
import {execFileSync} from 'node:child_process'
import {createHash} from 'node:crypto'
import {stripTypeScriptTypes} from 'node:module'
import {fileURLToPath} from 'node:url'
const repo=fileURLToPath(new URL('../',import.meta.url))
const out=resolve(process.argv[2])
if(out===resolve(repo)||existsSync(join(out,'lab'))||existsSync(join(out,'deploy')))throw Error('请选择独立候选目录')
if(existsSync(join(out,'office-skills/team-practice')))throw Error('含旧版组织技能目录，请使用独立的干净候选目录')
mkdirSync(out,{recursive:true})
const files={}
const hash=data=>createHash('sha256').update(data).digest('hex')
function put(file,data){
  mkdirSync(join(out,file,'..'),{recursive:true})
  writeFileSync(join(out,file),data)
  files[file]=hash(data)
}
function copy(file,as=file){put(as,readFileSync(join(repo,file)))}
for(const plugin of ['dsh-copy-path','dsh-table-copy'])
  for(const file of ['package.json','index.js','client.js','LICENSE'])copy('extensions/office/'+plugin+'/'+file)
copy('extensions/prime/index.mjs')
copy('extensions/prime/compat.mjs')
copy('extensions/prime/views.mjs')
for(const leaf of ['package.json','index.mjs','client.js'])copy('extensions/crew/'+leaf)
for(const leaf of ['package.json','index.mjs','client.js','scan.py','rules.json','requirements.txt'])copy('extensions/file-risk/'+leaf)
for(const file of ['package.json','package-lock.json','launch.mjs','office-runtime.lock','office-runtime.json'])copy('distribution/'+file,file)
for(const file of ['extensions/xingzhou/capture.mjs','extensions/xingzhou/community/events.mjs',
  'extensions/xingzhou/community/events.LICENSE','extensions/xingzhou/community/subjects.mjs',
  'extensions/xingzhou/community/subjects.LICENSE','extensions/xingzhou/client.js','extensions/xingzhou/package.json','extensions/xingzhou/purpose.mjs','platform/egress/gateway.py','platform/egress/native_api.py',
  'services/requirements.txt','platform/egress/local.json','platform/egress/clearance.py','ops/control.py','ops/provider.py','ops/recovery.py','ops/runtime.py','ops/transfer.py',
  'ops/terminal.py','ops/migrate_space.py','ops/central.py','ops/it.py','ops/preflight.py','ops/wisdom.py','ops/weknora.override.yml'])copy(file)
put('extensions/xingzhou/index.js',stripTypeScriptTypes(readFileSync(join(repo,'extensions/xingzhou/index.ts'),'utf8')))
for(const f of readdirSync(join(repo,'services/organization')))if(f.endsWith('.py'))copy('services/organization/'+f)
for(const f of readdirSync(join(repo,'distribution/skills'))){
  if(!/^[a-z0-9_-]+$/.test(f))throw Error('技能路径不合规')
  copy('distribution/skills/'+f+'/SKILL.md','skills/'+f+'/SKILL.md')
}
for(const f of readdirSync(join(repo,'distribution/office-skills')).sort()){
  if(!/^[a-z0-9_-]+$/.test(f))throw Error('办公技能路径不合规')
  copy('distribution/office-skills/'+f+'/SKILL.md',f==='team-practice'?'extensions/xingzhou/team-practice.md':'office-skills/'+f+'/SKILL.md')
}
const version=JSON.parse(readFileSync(join(out,'package.json')))
const lock=JSON.parse(readFileSync(join(out,'package-lock.json')))
const pythonVersion=readFileSync(join(out,'services/organization/store.py'),'utf8').match(/^VERSION = "(.+)"$/m)?.[1]
const components=[lock.version,lock.packages[''].version,pythonVersion,
  JSON.parse(readFileSync(join(out,'platform/egress/local.json'))).release,
  ...['extensions/xingzhou/package.json','extensions/crew/package.json'].map(path=>JSON.parse(readFileSync(join(out,path))).version)]
if(!components.every(v=>v===version.version))throw Error('两端发行版本不一致')
if(!Object.entries(version.dependencies).every(([k,v])=>lock.packages['node_modules/'+k]?.version===v))throw Error('Node 直接依赖与锁不一致')
const git=(...args)=>execFileSync('git',args,{cwd:repo,encoding:'utf8',windowsHide:true}).trim()
const source=git('rev-parse','HEAD')
const dirty=!!git('status','--porcelain','--','desktop','distribution','extensions','services','platform/egress','ops')
const requirements=readFileSync(join(out,'services/requirements.txt'),'utf8')
const graphiti=requirements.match(/^graphiti-core==([^\s]+)$/m)?.[1]
if(!graphiti)throw Error('未锁定 Graphiti 版本')
const manifest={release_id:version.version,dsh:version.dependencies['@deepseek-ai/dsh'],
  dsh_build:'a27af8b2726eccfcbdbffc1c79b5100248bb81bc',profile_digest:files['launch.mjs'],
  extension_digest:hash(JSON.stringify(Object.entries(files).filter(([k])=>k.startsWith('extensions/')))),
  gateway_policy:files['platform/egress/local.json'],weknora:'v0.9.3',neo4j_version:'2025.10.1',
  graphiti,apoc_version:'2025.10.1',migration_version:1,source_inventory:source,source_dirty:dirty,weknora_image_digest:'sha256:2d702f580a7e757ff69e8b4a26b43a00fd2e970b83d2a84743b81a661b9fc418',
  parser_version:null,embedding_id:null,embedding_dimension:null,restore_point:null,environment:'managed-candidate',files}
writeFileSync(join(out,'release.json'),JSON.stringify(manifest,null,2)+'\n')
console.log(manifest.release_id,Object.keys(files).length,'files')
