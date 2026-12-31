"""Check the CLIs visible to the RC.5 web Office skill. No prompts, no writes, no keys."""
import hashlib,json,os,subprocess,sys
from pathlib import Path

def probe(python, node):
    if os.name!="nt":raise ValueError("Windows")
    python=Path(python).resolve(strict=True)
    node=Path(node).resolve(strict=True)
    if python.name.lower()!="python.exe" or node.name.lower()!="node.exe":raise ValueError("runtime")
    base=Path(os.environ["SystemRoot"])
    roots=[node.parent,base/"System32",base,base/"System32"/"WindowsPowerShell"/"v1.0",base/"System32"/"Wbem"]
    env={k:os.environ[k] for k in ("SystemRoot","WINDIR","ComSpec","PATHEXT","ProgramData") if k in os.environ}
    env["PATH"]=os.pathsep.join(map(str,roots))
    visible=next((p/"python.exe" for p in roots if (p/"python.exe").is_file()),None)
    info=dict(launch_path_python=visible is not None,same_interpreter=visible is not None and visible.samefile(python),
              node_sha256=hashlib.sha256(node.read_bytes()).hexdigest(),release="1.0.0-rc.5",imports=False)
    if not info["same_interpreter"]:return info
    result=subprocess.run([str(python),"-I","-B","-c",
             "import sys,docx,openpyxl,pypdf;sys.exit(0 if sys.version_info[:2]==(3,12) else 1)"],
             cwd=python.parent,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
             creationflags=subprocess.CREATE_NO_WINDOW,env=env,timeout=40)
    info["imports"]=result.returncode==0
    return info

if __name__=="__main__":
    if len(sys.argv)!=3:raise SystemExit("office_path.py <terminal python.exe> <managed node.exe>")
    r=probe(*sys.argv[1:])
    print(json.dumps(r))
    raise SystemExit(0 if r["same_interpreter"] and r["imports"] else 1)
