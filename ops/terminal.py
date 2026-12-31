"""Employee launcher. Standard Python only. Handles and passwords stay in memory."""
import os
import shutil
import sys
import json
import threading
import subprocess
import hashlib
from contextlib import contextmanager
from pathlib import Path
from urllib.error import HTTPError,URLError
from urllib.parse import urlsplit
from urllib.request import Request,build_opener,ProxyHandler,HTTPRedirectHandler

ROOT=Path(__file__).resolve().parents[1]


class Direct(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None


def verify():
    meta=json.loads((ROOT/"release.json").read_bytes())
    for k,v in meta["files"].items():
        if hashlib.sha256((ROOT/k).read_bytes()).hexdigest()!=v:
            raise ValueError("installation")
    spec=json.loads((ROOT/"office-runtime.json").read_bytes())
    runtime=ROOT/"primary-runtime"
    if json.loads((runtime/"runtime.json").read_bytes())!=spec["manifest"]:
        raise ValueError("runtime")
    for file in ("python/python.exe","node/bin/node.exe","pnpm/bin/pnpm.mjs"):
        if not (runtime/"dependencies"/file).is_file():
            raise ValueError("dependency")
    return meta["release_id"]


def renew_session(post,lease,stop):
    """Retry only the same short lease on a transient transport error, never login or a model request."""
    for delay in (0,2,8):
        if stop.wait(delay):
            return False
        try:
            reply=post("renew",lease=lease)
            return isinstance(reply,dict) and reply.get("status")=="ok"
        except HTTPError as exc:
            exc.close()
            if exc.code not in (502,503,504):
                return False
        except (URLError,TimeoutError,ConnectionError):
            continue
        except Exception:
            return False
    return False


@contextmanager
def connect(server,name,password,device,directory,workspace="desk",domain="org",*,fixture=False,crew=True):
    url=urlsplit(server)
    if (url.scheme!="https" and not (fixture and url.scheme=="http" and url.hostname=="127.0.0.1")) or (
            not url.hostname or url.username or url.path or url.query or url.fragment):
        raise ValueError("server")
    release=verify()
    opener=build_opener(ProxyHandler({}),Direct())
    def post(op,body=None,lease=None):
        headers={"content-type":"application/json"}
        if lease:
            headers["authorization"]="Bearer "+lease
        req=Request(server+"/terminal/"+op,data=json.dumps(body or {}).encode(),headers=headers)
        with opener.open(req,timeout=18) as response:
            return json.load(response)
    data=post("login",dict(release=release,delivery_protocol="version-links-v1",name=name,password=password,device=device,workspace=workspace,domain=domain))
    del password
    ticket=data["ticket"]
    # RC.7 workspace v3 must never upgrade the RC.6 directory in place.
    stop=threading.Event()
    child=None
    try:
        if release!=data["release"] or data.get("delivery_protocol")!="version-links-v1":
            raise ValueError("release")
        ticket.update(crew=crew is not False,directory=str((Path(directory)/"workspace-v3").resolve()),gateway=server,
                      organization=server if domain=="org" else None)
        env={k:os.environ[k] for k in ("SystemRoot","WINDIR","PATH","USERPROFILE","TEMP","TMP",
             "ProgramFiles","ProgramFiles(x86)","LOCALAPPDATA","ComSpec","PATHEXT","SystemDrive","ProgramData")
             if k in os.environ}
        env.update(XZ_RISK_PYTHON=sys.executable,NODE_USE_SYSTEM_CA="1")
        # Restore only machine-installed PowerShell 7 discovery, never a project-local PATH.
        shell=shutil.which("pwsh.exe")
        if shell and env.get("ProgramFiles") and Path(shell).resolve().is_relative_to(Path(env["ProgramFiles"]).resolve()):
            env["XZ_OFFICE_PWSH"]=str(Path(shell).resolve())
        node=ROOT/"primary-runtime/dependencies/node/bin/node.exe"
        child=subprocess.Popen([str(node),str(ROOT/"launch.mjs")],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
              stderr=subprocess.DEVNULL,env=env,text=True,encoding="utf8",creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        child.stdin.write(json.dumps(ticket)+"\n")
        child.stdin.flush()
        address=json.loads(child.stdout.readline())["address"]
        if not address.startswith("http://127.0.0.1:"):
            raise ValueError("address")
        def heartbeat():
            while not stop.wait(240) and child.poll() is None:
                if not renew_session(post,data["lease"],stop):
                    if not stop.is_set():
                        child.stdin.close()
                    return
        thread=threading.Thread(target=heartbeat,daemon=True)
        thread.start()
        try:
            yield address,child
        finally:
            stop.set()
            thread.join(20)
    finally:
        try:
            if child:
                child.stdin.close()
                child.wait(timeout=18)
                child.stdout.close()
        finally:
            post("logout",lease=data["lease"])


def main():
    import tkinter as tk
    from tkinter import ttk
    import webbrowser
    config=json.loads((ROOT/"workstation.json").read_bytes())
    window=tk.Tk()
    window.title("星舟 · 个人工作台")
    frame=ttk.Frame(window,padding=24)
    frame.pack()
    ttk.Label(frame,text="登录星舟",font=("Microsoft YaHei UI",16)).pack(anchor="w")
    fields=[]
    for title in ("账号","密码"):
        ttk.Label(frame,text=title).pack(anchor="w",pady=(14,3))
        x=ttk.Entry(frame,width=36,show="●" if fields else "")
        x.pack()
        fields.append(x)
    notice=tk.StringVar(value="使用本机已登记的独立账号")
    ttk.Label(frame,textvariable=notice).pack(pady=12)
    from contextlib import ExitStack
    stack=ExitStack()
    def close():
        try:
            stack.close()
        finally:
            window.destroy()
    def enter():
        start.config(state="disabled")
        notice.set("正在连接个人工作空间…")
        window.update_idletasks()
        try:
            address,child=stack.enter_context(connect(config["server"],fields[0].get(),fields[1].get(),
                config["device"],Path(os.environ["LOCALAPPDATA"])/"Xingzhou"/"spaces",config.get("workspace","desk"),crew=config.get("crew",True)))
        except Exception:
            notice.set("连接失败，请核对登录、设备及服务状态。")
            start.config(state="normal")
            return
        finally:
            fields[1].delete(0,"end")
        def watch():
            if child.poll() is not None:
                close()
            else:
                window.after(1500,watch)
        fields[0].config(state="disabled")
        fields[1].config(state="disabled")
        notice.set("工作台已连接。关闭此窗口将退出账号。")
        start.config(text="退出星舟",state="normal",command=close)
        webbrowser.open(address)
        watch()
    start=ttk.Button(frame,text="进入工作台",command=enter)
    start.pack(fill="x")
    window.protocol("WM_DELETE_WINDOW",close)
    window.mainloop()


if __name__=="__main__":
    main()
