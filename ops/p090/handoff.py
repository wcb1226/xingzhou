"""Assemble the offline IT envelope with a positive list. No service or key access."""
from pathlib import Path
import sys,json,hashlib,zipfile,subprocess,tempfile
sys.path.insert(0,str(Path(__file__).resolve().parent))
from site_check import BUILD,FILE,inspect
ROOT=Path(__file__).resolve().parents[2]
D=ROOT/"docs/evidence/P090"
def build():
    release=ROOT/".lab"/FILE
    inspect(release)
    gate=json.loads((D/"catalog-preflight.json").read_bytes())
    kit=ROOT/".lab"/("xingzhou-it-"+BUILD+".zip")
    files={FILE:release,"site_check.py":ROOT/"ops/p090/site_check.py","START.md":ROOT/"docs/archive/P087-P096/P090-IT.md",
           "weknora.qdrant.yml":ROOT/"ops/p089/weknora.qdrant.yml"}
    for n in ("catalog-preflight.json","catalog-staging.json","catalog-surface.json","catalog-release.json","catalog-pair.json",FILE+".sha256"):
        files["evidence/"+n]=D/n
    todo=dict(build=BUILD,environment="synthetic-only",employee_release=False,
              versions={k:None for k in gate["unconfirmed"]},
              verification={k:dict(owner_role="",evidence_id="",status="pending") for k in gate["external_gates"]})
    data={k:v.read_bytes() for k,v in files.items()}
    data["readiness.json"]=(json.dumps(todo,indent=2)+"\n").encode()
    with zipfile.ZipFile(kit,"x",compression=zipfile.ZIP_DEFLATED) as z:
        for k,v in data.items():
            z.writestr(zipfile.ZipInfo(k,date_time=(2026,12,25,0,0,0)),v,compress_type=zipfile.ZIP_DEFLATED)
    with tempfile.TemporaryDirectory() as tmp,zipfile.ZipFile(kit) as z:
        assert sorted(z.namelist())==sorted(data)
        z.extractall(tmp)
        report=json.loads(subprocess.check_output([sys.executable,"-I","-B",str(Path(tmp)/"site_check.py")]))
        assert report["verified_files"]==41 and not report["employee_release"]
    stamp=hashlib.sha256(kit.read_bytes()).hexdigest()+"  "+kit.name
    (D/(kit.name+".sha256")).write_text(stamp+"\n",encoding="ascii",newline="\n")
    print(stamp)
if __name__=="__main__":build()
