"""Reuse the P090 standalone checker. Pin only the release in the exported isolated kit."""
import json,hashlib,subprocess,sys,tempfile,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
LAB=ROOT/".lab"
packed=sys.argv[1:]==["--packed"]
evidence=packed or sys.argv[1:]==["--evidence"]
clarity=evidence or sys.argv[1:]==["--clarity"]
fusion=clarity or sys.argv[1:]==["--fusion"]
legacy=sys.argv[1:]==["--legacy"]
scope=legacy or sys.argv[1:]==["--scope"]
OUT=ROOT/"docs/evidence"/("P096/packed" if packed else "P096" if evidence else "P095/ready" if clarity else "P095/final" if fusion else "P093" if legacy else "P092" if scope else "P091")
BUILD="0.26.0-rc.18"
PIN="181bf056591db7f2bb0a1a6d4c5d007d3e4a85c35e611f30cc7b6756a4ba2ddf"
if scope:
    BUILD="0.26.0-rc.19"
    PIN="3fd47d93c6a755a247c6a6b9a705f435919b09eb07fe6a747109c4bce1529d84"
if legacy:
    BUILD="0.26.0-rc.20"
    PIN="bc9af2ab4c6ec328856857a83b182d3d22f9607265b6fb266e1d125e15c98545"
if fusion:
    BUILD="0.26.0-rc.23"
    PIN="3dc08f0ef8b9624c5620f22b2ea82c945fdae09dff019efec638b01e8a480cab"
if clarity:
    BUILD="0.26.0-rc.24"
    PIN="1dc46ca503aa0e1bbc55573e8bfcc64e5035aa1b2ad86f8ba3651f15bc383f02"
if evidence:
    BUILD="0.26.0-rc.25"
    PIN="67ce99e323f9535bc507e633bb8d2e7ab91e0b235d77c533b878ae50a8d0a8c0"
if packed:
    BUILD="0.26.0-rc.26"
    PIN="6dd66ef0ecab43686383fff463725b4014aaec770db2bcafe6fa1793a6cd0ffb"
FILE="xingzhou-"+BUILD+".zip"
def read(f):return json.loads(f.read_bytes())
def sha(b):return hashlib.sha256(b).hexdigest()
def checker():
    old=(ROOT/"ops/p090/site_check.py").read_text(encoding="utf8")
    oldpin=(ROOT/"docs/evidence/P090/xingzhou-0.26.0-rc.17.zip.sha256").read_text().split()[0]
    assert old.count(oldpin)==1
    new=BUILD.split("-")[-1]
    if fusion:
        old=old.replace("len(files)==41","len(files)==43").replace("len(z.namelist())==42","len(z.namelist())==44")
    return old.replace(oldpin,PIN).replace("rc.17",new).replace("RC.17",new.upper()).encode()
def build():
    assert sha((LAB/FILE).read_bytes())==PIN
    preflight=read(OUT/"preflight.json")
    assert not preflight["ready_for_live"] and not preflight["integrity_errors"]
    todo=dict(build=BUILD,environment="synthetic-only",employee_release=False,
        versions={k:None for k in preflight["unconfirmed"]},
        verification={k:dict(owner_role="",evidence_id="",status="pending") for k in preflight["external_gates"]})
    manual="P096-IT.md" if packed else "P096-RC25-IT.md" if evidence else "P095-IT.md" if clarity else "P095-RC23-IT.md" if fusion else OUT.name+"-IT.md"
    manuals=ROOT/"docs" if packed else ROOT/"docs/archive/P087-P096"
    files={FILE:(LAB/FILE).read_bytes(),"site_check.py":checker(),"START.md":(manuals/manual).read_bytes(),
           "weknora.qdrant.yml":(ROOT/"ops/p089/weknora.qdrant.yml").read_bytes(),
           "readiness.json":(json.dumps(todo,indent=2)+"\n").encode()}
    kit=LAB/("xingzhou-it-"+BUILD+".zip")
    with tempfile.TemporaryDirectory(dir=LAB) as tmp:
        tmp=Path(tmp)
        cli=[sys.executable,"-I","-B",str(tmp/"site_check.py")]
        (tmp/"site_check.py").write_bytes(files["site_check.py"])
        stage=json.loads(subprocess.check_output(cli+["--archive",LAB/FILE,"--installed",LAB/("p096-pack" if packed else "p096-it" if evidence else "p095-ready" if clarity else "p095-final" if fusion else "p093-it" if legacy else "p092-it" if scope else "p091-it"),
                                                       "--python-target",LAB/("p096-python" if evidence else "p090-python")]))
        assert not stage["employee_release"] and stage["verified_files"]==(43 if fusion else 41)
        assert subprocess.run(cli+["--archive",LAB/("xingzhou-0.26.0-rc.25.zip" if packed else "xingzhou-0.26.0-rc.24.zip" if evidence else "xingzhou-0.26.0-rc.23.zip" if clarity else "xingzhou-0.26.0-rc.22.zip" if fusion else "xingzhou-0.26.0-rc.19.zip" if legacy else "xingzhou-0.26.0-rc.18.zip" if scope else "xingzhou-0.26.0-rc.17.zip")],capture_output=True).returncode!=0
        stage.update(previous_rejected=True,node=subprocess.check_output(["node","--version"]).decode().strip(),
                     python=sys.version.split()[0],shared_python_target=not evidence,isolated_node_install=True)
        (OUT/"staging.json").write_text(json.dumps(stage,indent=2)+"\n",encoding="utf8",newline="\n")
        for name in ("preflight.json","staging.json","release.json","wire.json","permissions.json",FILE+".sha256"):
            files["evidence/"+name]=(OUT/name).read_bytes()
        if evidence:
            for item in (("layout",) if packed else ("delta","diagnosis")):
                files["evidence/"+item+".json"]=(OUT/(item+".json")).read_bytes()
            files["return_check.py"]=(ROOT/"ops/p096/return_check.py").read_bytes()
            if packed:
                files["return_check.py"]=files["return_check.py"].replace(b"rc.25",b"rc.26").replace(b"RC.25",b"RC.26")
                for item in ("delta","diagnosis","transport"):
                    files["evidence/"+item+".json"]=(OUT.parent/(item+".json")).read_bytes()
            (tmp/"return_check.py").write_bytes(files["return_check.py"])
            (tmp/"readiness.json").write_bytes(files["readiness.json"])
            waiting=json.loads(subprocess.check_output([sys.executable,"-I","-B",tmp/"return_check.py"]))
            assert len(waiting["pending"])==13 and not waiting["complete"] and not waiting["employee_release"]
        with zipfile.ZipFile(kit,"x") as z:
            for name,v in files.items():
                z.writestr(zipfile.ZipInfo(name,date_time=(2026,12,26,0,0,0)),v,compress_type=zipfile.ZIP_DEFLATED)
        with zipfile.ZipFile(kit) as z:
            assert sorted(files)==sorted(z.namelist())
            z.extractall(tmp)
        assert json.loads(subprocess.check_output(cli))["archive_sha256"]==PIN
    stamp=sha(kit.read_bytes())+"  "+kit.name
    (OUT/(kit.name+".sha256")).write_text(stamp+"\n",encoding="ascii",newline="\n")
    print(stamp)
if __name__=="__main__":build()
