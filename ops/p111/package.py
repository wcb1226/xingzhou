"""Build two deterministic distributions from one clean manifest. Source and lockfiles only."""
import hashlib,json,sys,zipfile,subprocess
from io import BytesIO
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
SITE=ROOT/".lab/p111"
APP=SITE/"rc3"
OUT=SITE/"delivery"
EVIDENCE=ROOT/"docs/evidence/P111"
BUILD="1.0.0-rc.3"
def digest(b):
    return hashlib.sha256(b).hexdigest()

def encode(obj):
    return (json.dumps(obj,ensure_ascii=False,indent=2,sort_keys=True)+"\n").encode()

def archive(files):
    stream=BytesIO()
    with zipfile.ZipFile(stream,"w") as z:
        for k,v in sorted(files.items()):
            assert ".." not in k and not k.startswith("/") and "\\" not in k
            z.writestr(zipfile.ZipInfo(k),v,compress_type=zipfile.ZIP_DEFLATED)
    return stream.getvalue()

def build():
    assert __debug__ and sys.flags.isolated
    subprocess.run(["node","ops/build.mjs",str(APP)],cwd=ROOT,check=True)
    meta=json.loads((APP/"release.json").read_bytes())
    assert meta["release_id"]==BUILD and not meta["source_dirty"]
    files={k:(APP/k).read_bytes() for k in meta["files"]}
    assert all(digest(v)==meta["files"][k] for k,v in files.items())
    terminal={k:v for k,v in files.items() if k.startswith(("extensions/","skills/"))
              or k in ("ops/terminal.py","launch.mjs","package.json","package-lock.json")}
    server={k:v for k,v in files.items() if k not in terminal}
    assert "ops/it.py" in server and "services/organization/temporal.py" in server
    assert not any(k.startswith(("platform/","services/")) for k in terminal)
    pre=json.loads(subprocess.check_output([sys.executable,"-I","-B",str(APP/"ops/preflight.py")]))
    assert not pre["integrity_errors"] and len(pre["unconfirmed"])+len(pre["external_gates"])==13
    OUT.mkdir(exist_ok=True)
    EVIDENCE.mkdir(exist_ok=True,parents=True)
    (EVIDENCE/"release.json").write_bytes(encode(meta))
    (EVIDENCE/"preflight.json").write_bytes(encode(pre))
    archives={}
    for role,bundle in (("terminal",terminal),("server",server)):
        item=dict(meta,role=role,files={k:meta["files"][k] for k in bundle})
        bundle["release.json"]=encode(item)
        if role=="terminal":
            bundle["workstation.example.json"]=encode(dict(server="https://xingzhou.example.invalid",device="IT-DEVICE",workspace="desk"))
            bundle["启动星舟.pyw"]=b'from ops.terminal import main\nmain()\n'
            bundle["使用说明.txt"]="请先由 IT 完成工作台配置。双击启动星舟，使用独立账号登录。关闭登录窗口即退出。请勿将个人工作目录交给其他用户。".encode("utf-8-sig")
        else:
            bundle["P111-IT.md"]=(ROOT/"docs/P111-IT.md").read_bytes()
            bundle["site.json"]=encode(dict(pre,employee_release=False,
                evidence={k:None for k in pre["unconfirmed"]+pre["external_gates"]}))
        payload=archive(bundle)
        name="xingzhou-"+role+"-"+BUILD+".zip"
        (OUT/name).write_bytes(payload)
        with zipfile.ZipFile(BytesIO(payload)) as z:
            assert z.testzip() is None and len(z.namelist())==len(bundle)
            assert all(digest(z.read(k))==v for k,v in item["files"].items())
        archives[name]=dict(sha256=digest(payload),count=len(bundle),bytes=len(payload))
    (EVIDENCE/"packages.json").write_bytes(encode(archives))
    print(json.dumps(archives))

if __name__=="__main__":build()
