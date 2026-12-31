"""Offline RC.17 handoff check. Never loads application code or talks to a server."""
import argparse,hashlib,importlib.metadata,json,re,sys,zipfile
from pathlib import Path
BUILD="0.26.0-rc.17"
FILE="xingzhou-"+BUILD+".zip"
PIN="385ba3e237ecd8567142b404890a97b3a02ff28895b92012734ed70938267691"

def require(ok,code):
    if not ok:raise ValueError(code)

def sha(data):return hashlib.sha256(data).hexdigest()
def canonical(s):return re.sub("[-_.]+","-",s).lower()

def inspect(archive,installed=None,packages=None):
    require(archive.stat().st_size<2_000_000 and sha(archive.read_bytes())==PIN,"archive_digest")
    with zipfile.ZipFile(archive) as z:
        meta=json.loads(z.read("release.json"))
        files=meta["files"]
        require(len(files)==41 and len(z.namelist())==42 and set(z.namelist())==set(files)|{"release.json"},"inventory")
        require(meta["environment"]=="synthetic-only" and meta["release_id"]==BUILD,"mode")
        for name,h in files.items():
            require(sha(z.read(name))==h,"file_digest")
        cfg=json.loads(z.read("platform/egress/local.json"))
        require(cfg["release"]==BUILD and cfg["external_requests"]==0 and cfg["environment"]=="synthetic-only","external")
        direct=json.loads(z.read("package.json"))["dependencies"]
        require(direct["@deepseek-ai/dsh"]==meta["dsh"],"dsh")
        pinned={}
        for f in ("services/requirements.txt","extensions/file-risk/requirements.txt"):
            for line in z.read(f).decode().splitlines():
                if line.strip() and not line.lstrip().startswith("#"):
                    k,v=line.strip().split("==")
                    pinned[canonical(k)]=v
        checks=dict(release=BUILD,archive_sha256=PIN,verified_files=len(files),
                    simulation_only=True,external_requests=0,employee_release=False,
                    installed_files=None,node_direct=None,python_packages=None)
        if installed:
            root=installed.resolve(strict=True)
            for name in z.namelist():
                path=(root/name).resolve(strict=True)
                require(path.is_relative_to(root) and path.read_bytes()==z.read(name),"installed_file")
            checks["installed_files"]=len(files)
            for name,ver in direct.items():
                path=(root/"node_modules"/name/"package.json").resolve(strict=True)
                require(path.is_relative_to(root),"shared_node_modules")
                dep=json.loads(path.read_bytes())
                require(dep["name"]==name and dep["version"]==ver,"installed_node")
            checks["node_direct"]=len(direct)
        if packages:
            entries=list(importlib.metadata.distributions(path=[str(packages.resolve(strict=True))]))
            actual={canonical(d.metadata["Name"]):d.version for d in entries}
            require(len(entries)==len(actual) and actual==pinned,"python_packages")
            checks["python_packages"]=len(actual)
        return checks

def main():
    args=argparse.ArgumentParser()
    args.add_argument("--archive",type=Path,default=Path(__file__).resolve().parent/FILE)
    args.add_argument("--installed",type=Path)
    args.add_argument("--python-target",type=Path)
    a=args.parse_args()
    try:
        print(json.dumps(inspect(a.archive,a.installed,a.python_target),indent=2))
    except (OSError,ValueError,KeyError,zipfile.BadZipFile) as e:
        code=str(e) if type(e) is ValueError and re.fullmatch("[a-z_]+",str(e)) else "read_or_format"
        print(json.dumps(dict(error=code,employee_release=False)))
        return 1
    return 0
if __name__=="__main__":sys.exit(main())
