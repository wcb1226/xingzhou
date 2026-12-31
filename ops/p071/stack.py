"""Run only from the candidate supervisor. Private pipes for transient credentials, no old state."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time

SRC=Path(__file__).resolve().parent
PKG=SRC.parents[1]/".lab/p071-linux-pg"
CACHE=Path("/srv/xingzhou-hr-pilot/downloads")
PG=Path("/tmp/xz-candidate71-pg")
WK=Path("/tmp/xz-candidate71-stack")
os.umask(0o077)
ROOT=PG if os.getuid()==65534 else WK
if (ROOT==WK and os.getuid()!=47163) or ROOT.is_symlink():
    raise RuntimeError("wrong worker")
if not ROOT.exists():
    ROOT.mkdir(mode=0o700)
    (ROOT/".xz71").touch()
if ROOT.stat().st_uid!=os.getuid() or (ROOT.stat().st_mode & 0o077) or not (ROOT/".xz71").is_file():
    raise RuntimeError("not our workspace")
os.chdir(ROOT)
os.environ.update(HOME=str(ROOT),USER="nobody" if ROOT==PG else "xz71",LANG="C.UTF-8")


def cmd(*args,**options):
    subprocess.run(args,check=True,stdout=subprocess.DEVNULL,**options)


def install():
    if (ROOT/"installed").exists():
        return
    if ROOT==PG:
        prefix=ROOT/"pgserver/pginstall"
        for part in ("pgserver","pgserver.libs"):
            shutil.copytree(PKG/part,ROOT/part,dirs_exist_ok=True)
        for f in (prefix/"bin").iterdir(): f.chmod(0o700)
        print(subprocess.check_output([prefix/"bin/postgres","--version"],text=True).strip())
    else:
        lock=json.loads((SRC/"artifacts.json").read_text())
        for name,want in lock.items():
            h=hashlib.sha256()
            with (CACHE/name).open("rb") as f:
                for block in iter(lambda:f.read(1<<20),b""):h.update(block)
            if h.hexdigest()!=want:raise RuntimeError("installer checksum")
        def unpack(archive,folder,strip=0):
            (ROOT/folder).mkdir(parents=True,exist_ok=True)
            cmd("tar","-xzf",CACHE/archive,"--no-same-owner","--strip-components="+str(strip),"-C",ROOT/folder)
        for part in (8,9,11,14):
            unpack("app%d.tgz"%part,"dist")
        unpack("ui8.tgz","web",4)
        unpack("java.tar.gz","jre",1)
        unpack("neo4j.ready.tgz","neo",1)
        (ROOT/"runtime/bge").mkdir(exist_ok=True,parents=True)
        for model in ("tokenizer.json","model_quantized.onnx"):
            shutil.copyfile(CACHE/model,ROOT/"runtime/bge"/model)
        cmd(sys.executable,"-m","pip","install","--target",ROOT/"onnx","--no-index","--no-deps",
            "--disable-pip-version-check",*[CACHE/f for f in lock if f.endswith(".whl")])
        jar=ROOT/"neo/labs/apoc-2025.10.1-core.jar"
        shutil.copyfile(jar,ROOT/"neo/plugins"/jar.name)
        cfg=ROOT/"dist/app/config/config.yaml"
        text=cfg.read_text().replace("port: 8080","port: 27088",1).replace('host: "0.0.0.0"','host: "127.0.0.1"',1)
        if 'host: "127.0.0.1"' not in text[:200] or "port: 27088" not in text[:200]:raise RuntimeError("wk host")
        cfg.write_text(text)
        print("checked 12 source artifacts, WeKnora + ONNX + Neo4j with APOC")
    (ROOT/"installed").touch()


def wait(process,port,host="127.0.0.1"):
    for _ in range(200):
        if process.poll() is not None:
            raise RuntimeError("service exited on port "+str(port))
        try:
            with socket.create_connection((host,port),timeout=.5):return
        except OSError:time.sleep(.25)
    raise RuntimeError("startup timeout "+str(port))


def terminate(p):
    if p.poll() is None:
        p.terminate()
        try: p.wait(12)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


def launch(stack,run,name,execs,**kwargs):
    log=stack.enter_context((run/(name+".log")).open("wb"))
    p=subprocess.Popen(execs,stdin=subprocess.DEVNULL,stdout=log,stderr=log,**kwargs)
    stack.callback(terminate,p)
    return p


def pg(stack,run):
    exe=ROOT/"pgserver/pginstall/bin"
    pw=secrets.token_hex(22)
    key=run/"password"
    key.write_text(pw+"\n")
    cmd(exe/"initdb","-U","operator","-A","scram-sha-256","--no-locale","--encoding=UTF8",
        "--pwfile="+str(key),"-D",run/"db")
    key.unlink()
    proc=launch(stack,run,"pg",[exe/"postgres","-D",run/"db","-h","127.0.0.1","-p","27432","-k",run])
    wait(proc,27432)
    userpw=secrets.token_hex(22)
    sql="CREATE ROLE xzapp LOGIN PASSWORD '"+userpw+"'; CREATE DATABASE xzledger OWNER xzapp;"
    cmd(exe/"psql","-X","-v","ON_ERROR_STOP=1","-U","operator","-h","127.0.0.1","-p","27432","postgres",
        env=dict(os.environ,PGPASSWORD=pw),input=sql.encode())
    return dict(database="postgresql+psycopg://xzapp:"+userpw+"@127.0.0.1:27432/xzledger")


def neo(stack,run):
    base=ROOT/"neo"
    home=run/"graph"
    home.mkdir()
    for name in ("bin","lib","plugins","licenses"):
        if (base/name).exists():(home/name).symlink_to(base/name,target_is_directory=True)
    shutil.copytree(base/"conf",home/"conf")
    for d in ("data","logs","run","import"):(home/d).mkdir()
    (home/"conf/neo4j.conf").write_text("""server.default_listen_address=127.0.0.1
server.default_advertised_address=127.0.0.1
server.http.listen_address=127.0.0.1:27474
server.bolt.listen_address=127.0.0.1:27687
server.jvm.additional=-Djava.net.preferIPv4Stack=true
server.memory.heap.initial_size=256m
server.memory.heap.max_size=512m
server.memory.pagecache.size=128m
dbms.security.auth_enabled=true
dbms.usage_report.enabled=false
""")
    env=dict(os.environ,NEO4J_HOME=str(home),NEO4J_CONF=str(home/"conf"),JAVA_HOME=str(ROOT/"jre"),
             PATH=str(ROOT/"jre/bin")+":/usr/bin:/bin")
    secret=secrets.token_hex(20)
    cmd(home/"bin/neo4j-admin","dbms","set-initial-password",secret,env=env,cwd=home)
    p=launch(stack,run,"neo",[home/"bin/neo4j","console"],env=env,cwd=home)
    wait(p,27687)
    return secret


def index_audit(run,key):
    """Compare digests of isolated IDs only, never send content or credentials to the parent."""
    import urllib.request
    path="http://127.0.0.2:27333/collections/xz89_512/points/scroll"
    client=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    data={"limit":512,"with_payload":["knowledge_id","chunk_id"],"with_vector":False}
    seen=set()
    total=0
    while True:
        req=urllib.request.Request(path,json.dumps(data).encode(),{"Content-Type":"application/json","api-key":key})
        with client.open(req,timeout=15) as response:
            page=json.load(response)["result"]
        for item in page["points"]:
            p=item["payload"]
            seen.add(p["knowledge_id"]+":"+p["chunk_id"])
            total+=1
        offset=page.get("next_page_offset")
        if offset is None:break
        data["offset"]=offset
    stats=(run/"wk.log").read_text(errors="ignore")
    return dict(points=total,distinct=len(seen),
                pairs=hashlib.sha256("\n".join(sorted(seen)).encode()).hexdigest(),
                rrf=stats.count("Result count after RRF fusion"),
                upsert_errors=stats.count("failed to upsert batch"))


def qdrant(stack,run,env):
    """Use the optional WeKnora compose backend in an empty loopback-only directory."""
    import tarfile
    archive=SRC.parents[1]/".lab/p089-qdrant-v1.16.2.tgz"
    expected="26cc11f4fbacfb5b1602d3eb1b6cf8d8edd64c9f152df69e5a82fdc1440341a0"
    executable=run/"qdrant"
    with archive.open("rb") as stream:
        if hashlib.sha256(stream.read()).hexdigest()!=expected:
            raise RuntimeError("Qdrant release checksum")
        stream.seek(0)
        with tarfile.open(fileobj=stream,mode="r:gz") as tar:
            item=tar.getmember("qdrant")
            if not item.isfile():raise RuntimeError("Qdrant file")
            with executable.open("xb") as dest:
                shutil.copyfileobj(tar.extractfile(item),dest)
    executable.chmod(0o700)
    key=secrets.token_hex(32)
    conf=dict(os.environ,QDRANT__SERVICE__HOST="127.0.0.2",QDRANT__SERVICE__HTTP_PORT="27333",
              QDRANT__SERVICE__GRPC_PORT="27334",QDRANT__SERVICE__API_KEY=key,
              QDRANT__TELEMETRY_DISABLED="true",QDRANT__STORAGE__PERFORMANCE__MAX_SEARCH_THREADS="4",
              QDRANT__STORAGE__OPTIMIZERS__DEFAULT_SEGMENT_NUMBER="2",QDRANT__LOG_LEVEL="WARN")
    p=launch(stack,run,"qdrant",[executable],cwd=run,env=conf)
    wait(p,27334,"127.0.0.2")
    env.update(LOG_LEVEL="info",RETRIEVE_DRIVER="qdrant",QDRANT_HOST="127.0.0.2",QDRANT_PORT="27334",QDRANT_API_KEY=key,
               QDRANT_USE_TLS="false",QDRANT_COLLECTION="xz89")


def wk(stack,run):
    password=neo(stack,run)
    embed=secrets.token_hex(20)
    handler=SRC.parents[1]/"contracts/p075/wk_peer.py" if sys.argv[1:]==["wisdom"] else SRC/"embedding.py"
    p=launch(stack,run,"embedding",[sys.executable,"-B",handler],env=dict(os.environ,
             PYTHONPATH=str(ROOT/"onnx"),XZ_BGE_ACCESS=embed,TOKENIZERS_PARALLELISM="false",OPENBLAS_NUM_THREADS="1"))
    wait(p,27186,"127.0.0.2")
    app=run/"app"
    shutil.copytree(ROOT/"dist/app",app,ignore=shutil.ignore_patterns("data","logs"))
    (app/"data/files").mkdir(parents=True)
    env=dict(os.environ,GIN_MODE="release",LOG_LEVEL="warn",DUCKDB_SKIP_EXTENSION_LOAD="1",DB_DRIVER="sqlite",
             DB_PATH=str(app/"data/wk.db"),RETRIEVE_DRIVER="sqlite",STORAGE_TYPE="local",
             LOCAL_STORAGE_BASE_DIR=str(app/"data/files"),STREAM_MANAGER_TYPE="memory",
             SSRF_WHITELIST="127.0.0.2",SSRF_DNS_WHITELIST_ONLY="true",
             NEO4J_ENABLE="true",NEO4J_URI="bolt://127.0.0.1:27687",NEO4J_USERNAME="neo4j",
             NEO4J_PASSWORD=password,WEKNORA_SANDBOX_MODE="disabled",
             JIEBA_DICT_DIR=str(ROOT/"dist/go/pkg/mod/github.com/yanyiwu/gojieba@v1.4.7/deps/cppjieba/dict"),
             WEKNORA_WEB_DIR=str(ROOT/"web"),JWT_SECRET=secrets.token_hex(30),SYSTEM_AES_KEY=secrets.token_hex(16),
             SERVER_HOST="127.0.0.1",SERVER_PORT="27088",CONCURRENCY_POOL_SIZE="3",
             DOCREADER_ADDR="127.0.0.1:27151",DOCREADER_TRANSPORT="grpc",DISABLE_REGISTRATION="false")
    if sys.argv[1:]==["hybrid"]:qdrant(stack,run,env)
    p=launch(stack,run,"wk",[app/"WeKnora"],env=env,cwd=app)
    wait(p,27088)
    wait(p,27687)
    if "QDRANT_API_KEY" in env:
        # Kept exclusively inside the disposable WSL worker.
        stack.index_key=env["QDRANT_API_KEY"]
    return dict(weknora="http://127.0.0.1:27088",bolt="bolt://127.0.0.1:27687",neo_auth=["neo4j",password],embed=embed)


def main():
    if sys.argv[1:]==["install"]:
        install()
        return
    if sys.argv[1:] not in (["run"],["wisdom"],["hybrid"]) or not (ROOT/"installed").exists() or sys.stdout.isatty():
        raise RuntimeError("supervisor required")
    import select
    with tempfile.TemporaryDirectory(dir=ROOT,prefix="case-") as w, contextlib.ExitStack() as stack:
        run=Path(w)
        try:
            info=(pg if ROOT==PG else wk)(stack,run)
            print(json.dumps(info),flush=True)
            # Only idle supervisors expire. EOF immediately tears down the worker.
            while select.select([sys.stdin],[],[],900)[0]:
                pulse=os.read(sys.stdin.fileno(),1)
                if pulse==b"?" and ROOT==WK and sys.argv[1:]==["hybrid"]:
                    try:info=index_audit(run,stack.index_key)
                    except Exception as exc:info={"error":type(exc).__name__}
                    print(json.dumps(info),flush=True)
                elif pulse!=b".":
                    break
            if ROOT==WK and sys.argv[1:]==["hybrid"]:
                import re
                lines=(run/"wk.log").read_text(errors="replace").splitlines()
                samples=[f"native upsert error lines {sum('failed to upsert batch' in s for s in lines)}"]
                print(json.dumps(samples),flush=True)
            if ROOT==WK and sys.argv[1:]==["wisdom"]:
                lines=(run/"embedding.log").read_text(errors="replace").splitlines()
                print(json.dumps({k:lines.count("fixture-"+k) for k in ("tag","graph","summary")}),flush=True)
        except Exception:
            # Only service and failure class. Never expose credentials or request bodies.
            for log in run.glob("*.log"):
                import re
                rows=log.read_text(errors="replace")
                print(log.name,sorted(set(re.findall(r"(?:\w+(?:Error|Exception)|panic|bind failed|not found|permission denied|unknown setting|FATAL)",rows,re.I)))[:14],file=sys.stderr)
            raise


if __name__=="__main__":main()
