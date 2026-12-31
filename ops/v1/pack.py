"""Seal only the clean V1 manifest. Reuse the existing offline site and receipt checks."""
import hashlib
import json
import subprocess
import sys
import tempfile
import zipfile
from io import BytesIO
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
LAB=ROOT/".lab"
APP=LAB/"v1/app"
OUT=ROOT/"docs/evidence/V1"
BUILD="1.0.0-rc.2"
FILE="xingzhou-"+BUILD+".zip"
KIT="xingzhou-it-"+BUILD+".zip"


def sha(b):
    return hashlib.sha256(b).hexdigest()


def encode(obj):
    return (json.dumps(obj,indent=2)+"\n").encode()


def archive(files):
    buf=BytesIO()
    with zipfile.ZipFile(buf,"w") as z:
        for name,data in sorted(files.items()):
            z.writestr(zipfile.ZipInfo(name,date_time=(2026,12,26,0,0,0)),data,compress_type=zipfile.ZIP_DEFLATED)
    return buf.getvalue()


def run(*args):
    return json.loads(subprocess.check_output([sys.executable,"-I","-B",*args]))


def build():
    if not __debug__:
        raise RuntimeError("Validation requires assertions")
    manifest=(APP/"release.json").read_bytes()
    meta=json.loads(manifest)
    assert meta["release_id"]==BUILD and not meta["source_dirty"] and len(meta["files"])==47
    assert meta["source_inventory"]==subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT).decode().strip()
    preflight=run(APP/"ops/preflight.py")
    assert not preflight["ready_for_live"] and not preflight["integrity_errors"]
    files={}
    for name,expected in meta["files"].items():
        path=(APP/name).resolve(strict=True)
        assert path.is_relative_to(APP.resolve()) and path.relative_to(APP.resolve()).as_posix()==name
        files[name]=path.read_bytes()
        assert sha(files[name])==expected
    app=archive(dict(files,**{"release.json":manifest}))
    old=(ROOT/"ops/p090/site_check.py").read_text("utf8")
    pin=(ROOT/"docs/evidence/P090/xingzhou-0.26.0-rc.17.zip.sha256").read_text().split()[0]
    assert old.count(pin)==1
    site=old.replace(pin,sha(app)).replace("0.26.0-rc.17",BUILD).replace("RC.17","V1")
    site=site.replace("len(files)==41","len(files)==47").replace("len(z.namelist())==42","len(z.namelist())==48")
    site=site.replace('meta["environment"]=="synthetic-only"','meta["environment"]=="managed-candidate"')
    site=site.replace("simulation_only=True","default_offline=True")
    receipt=(ROOT/"ops/p096/return_check.py").read_bytes().replace(b"0.26.0-rc.25",BUILD.encode()).replace(b"RC.25",b"V1")
    receipt=receipt.replace(b"synthetic-only",b"managed-candidate")
    todo=dict(build=BUILD,environment="managed-candidate",employee_release=False,
              versions={k:None for k in preflight["unconfirmed"]},
              verification={k:dict(owner_role="",evidence_id="",status="pending") for k in preflight["external_gates"]})
    kit=archive({FILE:app,"site_check.py":site.encode(),"START.md":(ROOT/"docs/V1-IT.md").read_bytes(),
                 "weknora.qdrant.yml":(ROOT/"ops/p089/weknora.qdrant.yml").read_bytes(),
                 "return_check.py":receipt,"readiness.json":encode(todo)})
    with tempfile.TemporaryDirectory(dir=LAB) as temp:
        t=Path(temp)
        with zipfile.ZipFile(BytesIO(kit)) as z:
            assert not z.testzip()
            z.extractall(t)
        stage=run(t/"site_check.py","--installed",APP,"--python-target",LAB/"v1/py-deps")
        extracted=t/"clean"
        with zipfile.ZipFile(BytesIO(app)) as z:
            z.extractall(extracted)
        clean=run(extracted/"ops/preflight.py")
        assert not clean["integrity_errors"] and clean["release"]==BUILD
        stage["clean_extract"]=True
        assert stage["archive_sha256"]==sha(app) and stage["verified_files"]==47 and not stage["employee_release"]
        waiting=run(t/"return_check.py")
        assert len(waiting["pending"])==13 and not waiting["complete"] and not waiting["employee_release"]
        stage.update(pending=len(waiting["pending"]),python=sys.version.split()[0],
                     node=subprocess.check_output(["node","--version"]).decode().strip())
    OUT.mkdir(exist_ok=True,parents=True)
    output={OUT/"release.json":manifest,OUT/"preflight.json":encode(preflight),OUT/"staging.json":encode(stage)}
    for name,data in [(FILE,app),(KIT,kit)]:
        output[LAB/name]=data
        output[OUT/(name+".sha256")]=(sha(data)+"  "+name+"\n").encode()
    for path,data in output.items():
        assert not path.exists() or path.read_bytes()==data,path.name
    for path,data in output.items():
        if not path.exists():
            with path.open("xb") as f:
                f.write(data)
        assert path.read_bytes()==data
    print(json.dumps(stage),sha(kit))


if __name__=="__main__":
    build()
