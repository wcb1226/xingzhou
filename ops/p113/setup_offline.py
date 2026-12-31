"""Fresh-directory install from IT-prepared dependency caches. Does not launch the product."""
import sys
import subprocess
import json
import shutil
import re
import argparse
import os
from importlib.util import find_spec
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent))
from delivery import prepare, require, verify_copy

def install(kit,role,destination,py_cache,node_cache=None,settings=None):
    require(sys.version_info[:2]==(3,12),"python_312")
    require(find_spec("venv") is not None,"full_python_required")
    py_cache=py_cache.resolve(strict=True)
    require(py_cache.is_dir(),"python_cache")
    uv=shutil.which("uv")
    require(uv,"uv")
    if role=="terminal":
        require(os.name=="nt","windows")
        require(find_spec("tkinter") is not None,"tkinter_required")
        import tkinter
        tkinter.Tcl().eval("info patchlevel")
        require(node_cache and node_cache.is_dir(),"npm_cache")
        node_cache=node_cache.resolve()
        npm=shutil.which("npm.cmd" if os.name=="nt" else "npm")
        require(npm and shutil.which("node"),"node")
        require(not re.search(r'[&|<>^%!\r\n"]',str(node_cache)+npm),"npm_cache_path")
    root=destination.resolve()
    prepare(kit,role,root,settings)
    # No user or service API credentials are passed to package tools.
    env={k:v for k,v in os.environ.items() if k.upper() in (
        "SYSTEMROOT","WINDIR","TEMP","TMP","PATH","PATHEXT","COMSPEC","PROGRAMFILES",
        "PROGRAMFILES(X86)","SYSTEMDRIVE","OS","PROGRAMDATA")}
    env.update(HOME=str(root),USERPROFILE=str(root),APPDATA=str(root/".config"),
               LOCALAPPDATA=str(root/".local"),UV_OFFLINE="1",UV_NO_CONFIG="1",
               GRAPHITI_TELEMETRY_ENABLED="false",npm_config_offline="true")
    def run(*args):
        return subprocess.run(list(map(str,args)),env=env,cwd=root,stdin=subprocess.DEVNULL,
            capture_output=True,check=True,timeout=600).stdout.decode("utf8",errors="replace").strip()
    run(sys.executable,"-I","-B","-m","venv","--without-pip",".venv")
    python=root/".venv"/("Scripts/python.exe" if os.name=="nt" else "bin/python")
    lock="terminal.lock" if role=="terminal" else "services/requirements.txt"
    run(uv,"pip","sync","--offline","--cache-dir",py_cache,"--python",python,
        "--link-mode","copy","--no-build",lock)
    run(uv,"pip","check","--offline","--cache-dir",py_cache,"--python",python)
    if role=="terminal":
        run(npm,"ci","--offline","--ignore-scripts","--no-audit","--no-fund","--cache",node_cache)
        run("node","--input-type=module","-e",
            "import fs from 'node:fs';const read=p=>JSON.parse(fs.readFileSync(p));"
            "if(read('node_modules/@deepseek-ai/dsh/package.json').version!==read('release.json').dsh)process.exit(1)")
        imports="import tkinter,openpyxl,docx,pypdf,terminal; terminal.verify()"
    else:
        imports="import it,graphiti_core; it.runtime.verify()"
    run(python,"-I","-B","-X","utf8","-c","import sys;sys.path.insert(0,'ops');"+imports)
    status=verify_copy(kit,role,root)
    status.update(dependencies_installed=True,imports=True)
    if role=="terminal":
        status["node"]=run("node","--version")
    return status

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("kit",type=Path)
    p.add_argument("role",choices=["terminal","server"])
    p.add_argument("destination",type=Path)
    p.add_argument("py_cache",type=Path)
    p.add_argument("--node-cache",type=Path)
    p.add_argument("--server")
    p.add_argument("--device")
    a=p.parse_args()
    try:
        settings=dict(server=a.server,device=a.device) if a.device or a.server else None
        print(json.dumps(install(a.kit,a.role,a.destination,a.py_cache,a.node_cache,settings)))
    except subprocess.CalledProcessError as exc:
        print("dependency_step_failed",Path(exc.cmd[0]).name,exc.returncode)
        if exc.cmd[0]==sys.executable or "-c" in exc.cmd:
            print("runtime_step", "import" if "-c" in exc.cmd else "environment")
        raise SystemExit(1)
