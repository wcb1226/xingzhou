"""Private drive for the existing crew panel. No MCP tools or public file URLs."""
import base64
import binascii
import os
from pathlib import Path
import re
import shutil
import tempfile
from .store import check, digest, now, uid, Denied
from .governance import authorized, scope
from . import collaboration as crew

BLOCK = 1024 * 1024
DAY = 86400
READS = {"list", "info", "part"}
WRITES = {"start", "commit", "cancel", "grant", "revoke", "trash", "restore", "move"}
# Logical names never form a server path.
def file_name(value):
    name = crew.string(value, 180)
    check("." in name and name.rsplit(".", 1)[1].lower() in crew.SUFFIXES
          and not re.search(r'[\x00-\x1f<>:"/\\|?*\u2066-\u2069]', name)
          and not re.match(r'(?i)^(?:com\d|lpt\d|aux|prn|nul|con)\s*\.', name), "filename")
    return name


def folder(value):
    label = crew.string(value, 80, True)
    check(label not in (".", "..") and not re.search(r'[\x00-\x1f/\\]', label), "invalid")
    return label


def owner_key(u):
    return digest([u[k] for k in ("issuer", "wk_org", "tenant", "wk", "subject")])


class Volume:
    """Private, single-service data directory. One immutable block per completed write."""
    def __init__(self, org, config, *, existing=False):
        path = Path(config["root"])
        check(path.is_absolute() and path.is_dir() and not path.is_symlink(), "drive_config")
        self.path = path.resolve() / ("xz-drive-" + digest(org))
        if existing:
            check(self.path.is_dir(), "drive_volume_required")
        else:
            self.path.mkdir(mode=0o700, exist_ok=True)
        check(not self.path.is_symlink() and self.path.is_dir(), "drive_config")
        self.trash_days = config["trash_days"]
        check(type(self.trash_days) is int and 1 <= self.trash_days <= 3650, "drive_config")
        self.member = config["member_bytes"]
        self.total = config["total_bytes"]
        self.max_file = config.get("max_file_bytes", 32 * BLOCK)
        check(all(type(x) is int for x in (self.member, self.total, self.max_file))
              and 0 < self.max_file <= min(32 * BLOCK, self.member) and self.member <= self.total, "drive_config")
        self.next_clean = 0
        self.read_failures = 0
        self.last_failure = None

    def block(self, vid, index):
        check(re.fullmatch(r"[a-zA-Z0-9_-]{30}", vid) and type(index) is int and 0 <= index < 32)
        path = self.path / f"{vid}.{index}.bin"
        check(not path.is_symlink(), "damaged")
        return path

    def stage(self, data):
        # Outside the database write transaction. A slow disk must not stall unrelated approvals.
        check(shutil.disk_usage(self.path).free >= 2 * BLOCK, "quota")
        with tempfile.NamedTemporaryFile(dir=self.path, prefix="in-", delete=False) as tmp:
            path = Path(tmp.name)
            try:
                tmp.write(data)
                tmp.flush()
                os.fsync(tmp.fileno())
            except Exception:
                tmp.close()
                path.unlink(missing_ok=True)
                raise
        return path

    def read(self, version, index):
        try:
            return self._read(version,index)
        except Denied as e:
            if e.code=="damaged":
                self.read_failures+=1
                self.last_failure=now()
            raise

    def _read(self, version, index):
        check(type(index) is int and 0 <= index < len(version["blocks"]), "invalid")
        try:
            with self.block(version["id"], index).open("rb") as source:
                data = source.read(BLOCK+1)
        except OSError:
            check(False, "damaged")
        check(len(data) == min(BLOCK, version["size"]-index*BLOCK)
              and digest(data) == version["blocks"][index], "damaged")
        return data


    def marker(self,name,value=None):
        path=self.path/name
        check(not path.is_symlink() and not self.path.is_symlink(),"drive_volume_required")
        try:
            if value is not None:
                with tempfile.NamedTemporaryFile(dir=self.path,prefix="stamp-",delete=False) as f:
                    tmp=Path(f.name)
                    try:
                        f.write(value.encode("ascii"))
                        f.flush()
                        os.fsync(f.fileno())
                    except Exception:
                        f.close()
                        tmp.unlink(missing_ok=True)
                        raise
                try:
                    os.replace(tmp,path)
                finally:
                    tmp.unlink(missing_ok=True)
            with path.open("rb") as f:
                return f.read(129).decode("ascii")
        except (OSError,UnicodeError):
            raise Denied("drive_volume_required")

    def check_id(self):
        check(self.volume_id and self.marker(".xz-volume")==self.volume_id,"drive_volume_required")


def attach(org, config, *, legacy_checkpoint=None):
    """Only a frozen, fully checked legacy copy can acquire a first volume identity."""
    from types import SimpleNamespace
    with org.db.read() as tx:
        paired=tx.get("drive_meta","volume")
        existing=any(tx.count(k) for k in ("drive_version","drive_upload","drive_file","drive_gc","drive_grant"))
        hold=tx.get("restore","hold")
    vol=Volume(org.db.org,config,existing=bool(existing or paired))
    if not paired:
        check(not hold,"drive_volume_required")
        if existing:
            check(legacy_checkpoint,"drive_migration_required")
        else:
            check(not any(vol.path.iterdir()),"drive_volume_required")
        with org.db.tx() as tx:
            check(not tx.get("drive_meta","volume") and not tx.get("restore","hold"),"stale")
            if existing:
                from recovery import TRANSIENT
                data={k:tx.items(k) for k in sorted(set(tx.buckets())-TRANSIENT)}
                check(digest(dict(schema=2,org=tx.org,content=data))==legacy_checkpoint,"drive_migration_required")
                _verify_records(vol,tx,full=True)
            paired=uid()
            check(not (vol.path/".xz-volume").exists(),"drive_volume_required")
            check(vol.marker(".xz-volume",paired)==paired,"drive_volume_required")
            tx.put("drive_meta","volume",paired)
    vol.volume_id=paired
    vol.check_id()
    with org.db.read() as tx:
        repair=verify_volume(SimpleNamespace(drive=vol),tx,full=bool(hold))
    # A missing draft block must not strand unrelated employees at ordinary startup.
    # Strict backup/restore checks still require all acknowledged blocks.
    if repair:
        with org.db.tx() as tx:
            check(not tx.get("restore","hold"),"pending_recovery")
            for vid,(item,bad) in repair.items():
                if tx.get("drive_upload",vid)==item:
                    tx.put("drive_upload",vid,dict(item,repair=sorted(set(item.get("repair",[]))|set(bad))))
                    tx.bump("drive/"+item["owner"])
    org.drive=vol


def usage(tx, key, delta, vol):
    for k, limit in ((key, vol.member), ("org", vol.total)):
        value = tx.get("drive_bytes", k, 0) + delta
        check(0 <= value and (delta <= 0 or value <= limit), "quota")
        tx.put("drive_bytes", k, value)


def index(tx, bucket, owner, key, add=True):
    refs = tx.get(bucket, owner, {})
    if add:
        refs[key] = True
    else:
        refs.pop(key, None)
    tx.put(bucket, owner, refs)


def owned(tx, owner):
    return tx.many("drive_file", tx.get("drive_own", owner, {})).values()


def unique(tx, owner, title, group, exclude=None):
    check(not any(r["id"] != exclude and not r["deleted"] and r["folder"] == group
                  and r["name"].casefold() == title.casefold() for r in owned(tx, owner)), "duplicate_file")


def detail(row, version):
    return dict(id=row["id"], name=version["name"], version=version["id"], number=version["number"],
                size=version["size"], at=version["at"], owner=row["owner"])


def permitted_grant(g, people, teams, s, message):
    if not g.get("delivery") and g.get("team"):
        # Direct cloud grants follow the current group, not a recipient snapshot.
        if not crew.team_ok(teams.get(g["team"]), people, s):
            return False
    elif not crew.access(g, people, teams, s):
        return False
    if not g.get("delivery"):
        # Leaving a group does not revoke its download grant. Disabling the owner does.
        owner = people.get(g["owner"])
        return bool(owner and g["recipients"].get(g["owner"]) == owner["epoch"]
                    and crew.audience_ok(owner, g["scope"]))
    # A live delivery must still carry this exact grant, including after recovery.
    return bool(message and g["delivery"] == message["id"] and g["id"] in message.get("drive_links", ())
                and message["owner"] == g["owner"] and crew.access(message, people, teams, s))


def access(tx, u, a):
    s = u["subject"]
    row = tx.get("drive_file", a["id"])
    check(row and not row["deleted"] and a["version"] in row["versions"])
    if row["principal"] != owner_key(u):
        key = a.get("grant")
        check(key in row["grants"])
        g = tx.get("drive_grant", key)
        check(g and g["version"] == a["version"] and g["file"] == row["id"] and
              permitted_grant(g, crew.directory(tx, u), tx.items("team"), s,
                              tx.get("team_item", g["delivery"]) if g.get("delivery") else None))
    version=tx.get("drive_version",a["version"])
    check(version and version["file"]==row["id"] and version["principal"]==row["principal"],"damaged")
    return row,version


def listing(tx, u, vol):
    owner = owner_key(u)
    s = u["subject"]
    items, shared, pending = [], [], []
    people, teams = crew.directory(tx, u), tx.items("team")
    mine = list(owned(tx, owner))
    check(all(r["principal"]==owner for r in mine), "damaged")
    grants = tx.many("drive_grant", tx.get("drive_inbox", s, {}))
    # Include legacy direct group grants without requiring a new index or migration.
    for gid, grant in tx.items("drive_grant").items():
        if not grant.get("delivery") and grant.get("team") and crew.team_ok(teams.get(grant["team"]), people, s):
            grants[gid] = grant
    deliveries = tx.many("team_item", [g["delivery"] for g in grants.values() if g.get("delivery")])
    visible = {k:g for k,g in grants.items() if permitted_grant(g, people, teams, s, deliveries.get(g.get("delivery")))}
    files = tx.many("drive_file", [g["file"] for g in visible.values()])
    versions = tx.many("drive_version", [r["versions"][-1] for r in mine] +
                       [g["version"] for g in visible.values()])
    for row in mine:
        v = versions[row["versions"][-1]]
        items.append(dict(detail(row, v), deleted=row["deleted"], purge_at=row.get("purge_at"),
                          folder=row["folder"], revision=row["revision"]))
    for key, g in visible.items():
        row = files.get(g["file"])
        if row and not row["deleted"] and key in row["grants"] and g["version"] in row["versions"]:
            source=deliveries.get(g.get("delivery"))
            shared.append(dict(detail(row, versions[g["version"]]), grant=key,
                               **({"delivery":source["id"],"subject":source["title"]} if source else {})))
    reserved = expired = 0
    for p in tx.many("drive_upload", tx.get("drive_pending", owner, {})).values():
        check(p["principal"]==owner,"damaged")
        if now() >= p["until"]:
            expired += p["size"]
            continue
        reserved += p["size"]
        pending.append(dict(id=p["id"], name=p["name"], size=p["size"], received=len(p["blocks"]), blocks=p["blocks"],
                            repair=p.get("repair", []), until=p["until"]))
    clearing = expired + sum(j["size"] for j in tx.items("drive_gc").values() if j["principal"] == owner)
    return dict(items=items, shared=shared, pending=pending, block=BLOCK, used=tx.get("drive_bytes", owner, 0),
                reserved=reserved, clearing=clearing, limit=vol.member, max_file=vol.max_file, trash_days=vol.trash_days)


def own_version(tx, u, ref):
    check(isinstance(ref, dict) and not ref.get("grant"), "source_changed")
    row = tx.get("drive_file", ref["id"])
    check(row and row["principal"] == owner_key(u) and not row["deleted"] and
          ref["version"] in row["versions"], "source_changed")
    check(row["revision"] == ref["revision"], "stale")
    v = tx.get("drive_version", ref["version"])
    check(v and v["principal"] == row["principal"] and v["file"] == row["id"], "damaged")
    return row, v


def share(tx, row, g, vid):
    g.update(file=row["id"], version=vid)
    tx.put("drive_grant", g["id"], g)
    row["grants"].append(g["id"])
    for recipient in g["recipients"]:
        if recipient != row["owner"]:
            index(tx, "drive_inbox", recipient, g["id"])
            tx.bump("drive/"+recipient)

def link_delivery(tx, u, message, refs):
    """Publish message + version grants in the same transaction. No file bytes in the message."""
    check(isinstance(refs, list), "invalid")
    message["drive_links"] = []
    linked = set()
    for ref in refs:
        row, v = own_version(tx, u, ref)
        check(row["id"] not in linked, "duplicate_file")
        linked.add(row["id"])
        # Take identity epochs and group membership stamps from the confirmed delivery only.
        g = {k: message[k] for k in ("owner", "scope", "team", "stamps", "recipients")}
        g.update(id=uid(), delivery=message["id"])
        share(tx, row, g, v["id"])
        row["revision"] += 1
        tx.put("drive_file", row["id"], row)
        message["drive_links"].append(g["id"])
    if refs:
        tx.bump("drive/"+u["subject"])


def delivery_files(tx, u, messages, people, teams):
    """Use the same membership and grant snapshot for the inbox and each open.
    Load just these deliveries in batches, without any file blocks or folder names."""
    grants=tx.many("drive_grant",[gid for m in messages for gid in m.get("drive_links",())])
    allowed=[(m["id"],gid,g) for m in messages for gid in m.get("drive_links",())
             if (g:=grants.get(gid)) and g.get("delivery")==m["id"]
             and permitted_grant(g,people,teams,u["subject"],m)]
    files=tx.many("drive_file",[g["file"] for _,_,g in allowed])
    versions=tx.many("drive_version",[g["version"] for _,_,g in allowed])
    out={}
    for message,gid,g in allowed:
        row=files.get(g["file"])
        version=versions.get(g["version"])
        if row and version and not row["deleted"] and gid in row["grants"] and g["version"] in row["versions"]:
            link=dict(detail(row,version),grant=gid,block=BLOCK)
            # An owner may compare versions without disclosing the private head to recipients.
            if row["principal"]==owner_key(u) and row["owner"]==u["subject"] and row["versions"][-1]!=g["version"]:
                link["newer"]=True
            out.setdefault(message,[]).append(link)
    return out


def linked_files(tx, u, message, people, teams):
    return delivery_files(tx,u,[message],people,teams).get(message["id"],[])


def unlink_delivery(tx, message):
    for gid in message.get("drive_links", []):
        g = tx.get("drive_grant", gid)
        if not g:
            continue  # Owner may already have revoked in the drive.
        check(g.get("delivery") == message["id"], "damaged")
        row = tx.get("drive_file", g["file"])
        drop_grant(tx, row, gid)
        row["revision"] += 1
        tx.put("drive_file", row["id"], row)
        tx.bump("drive/"+message["owner"])


def destinations(tx, u):
    from .membership import matching_library
    if not u.get("publisher") or not isinstance(u.get("targets"), dict):
        return {}
    return {a: kb for a, kb in u["targets"].items() if matching_library(tx, u, a, kb)}


def publication_source(tx, u, a):
    check(a.get("audience") in destinations(tx, u), "scope")
    _, v = own_version(tx, u, a["drive"])
    check(0 < v["size"] <= 8_000_000, "file_size")
    return v


def read_publication(org, token, parts, a):
    """Protect the disk read with two local checks. Native library checks remain in Organization.host."""
    with org.db.read() as tx:
        u = identity(tx, token)
        check(u["scope"] and scope(tx,u)==u["scope"], "stale")
        check(getattr(org, "drive", None) and a.get("confirm") is True, "disabled")
        org.confirmation(tx, u, parts, a)
        v = publication_source(tx, u, a)
    org.drive.check_id()
    raw = b"".join(org.drive.read(v, i) for i in range(len(v["blocks"])))
    check(v["size"] == len(raw), "damaged")
    return v, raw


def drop_grant(tx, row, key):
    check(key in row["grants"])
    g = tx.get("drive_grant", key)
    for s in g["recipients"]:
        index(tx, "drive_inbox", s, key, False)
        tx.bump("drive/"+s)
    row["grants"].remove(key)
    tx.drop("drive_grant", key)


def discard(tx, item):
    # Logical retirement and durable deletion request commit together. Never remove live bytes on rollback.
    tx.put("drive_gc", item["id"], dict(size=item["size"], principal=item["principal"], owner=item["owner"], at=now()))


def abandon(tx, p):
    discard(tx, p)
    tx.drop("drive_upload", p["id"])
    index(tx, "drive_pending", p["principal"], p["id"], False)


def collect(org):
    """Retire metadata in short transactions. Slow disk operations never hold the writer lock."""
    vol = getattr(org, "drive", None)
    if not vol or now() < vol.next_clean:
        return
    vol.check_id()
    with org.db.read() as tx:
        if tx.get("restore","hold"):
            return
        expired = sorted((p["until"],k) for k,p in tx.items("drive_upload").items() if now()>=p["until"])
        trash = sorted((t,k) for k,t in tx.items("drive_trash").items() if now()>=t)
    for _,key in expired[:32]:
        with org.db.tx() as tx:
            if tx.get("restore","hold"):
                return
            p = tx.get("drive_upload",key)
            if p and p["until"]<=now():
                abandon(tx,p)
                tx.bump("drive/"+p["owner"])
    for _,fid in trash[:16]:
        with org.db.tx() as tx:
            if tx.get("restore","hold"):
                return
            until = tx.get("drive_trash",fid)
            if until and now()>=until:
                r = tx.get("drive_file",fid)
                check(r and r["deleted"] and not r["grants"] and r["purge_at"]==until,"damaged")
                tx.drop("drive_trash",fid)
                for vid in r["versions"]:
                    discard(tx,tx.get("drive_version",vid))
                    tx.drop("drive_version",vid)
                index(tx,"drive_own",r["principal"],fid,False)
                tx.drop("drive_file",fid)
                tx.bump("drive/"+r["owner"])
    with org.db.read() as tx:
        jobs = tx.items("drive_gc")
    ready = sorted((j.get("at",0),k) for k,j in jobs.items() if j.get("retry_at",0)<=now())
    failed = False
    for _,vid in ready[:48]:
        with org.db.tx() as tx:
            if tx.get("restore","hold"):
                return
            job = tx.get("drive_gc",vid)
            if not job or job.get("retry_at",0)>now():
                continue
            check(not tx.get("drive_version",vid) and not tx.get("drive_upload",vid),"damaged")
            job.update(claim=uid(),retry_at=now()+300)
            tx.put("drive_gc",vid,job)
        ok = True
        try:
            vol.check_id()
            for n in range((job["size"]+BLOCK-1)//BLOCK):
                vol.block(vid,n).unlink(missing_ok=True)
        except (OSError,Denied):
            failed = True
            ok = False
        with org.db.tx() as tx:
            if tx.get("restore","hold"):
                return
            if tx.get("drive_gc",vid)!=job:
                continue
            if ok:
                usage(tx,job["principal"],-job["size"],vol)
                tx.drop("drive_gc",vid)
                if job.get("owner"):
                    tx.bump("drive/"+job["owner"])
            else:
                n=job.get("failures",0)+1
                job.pop("claim",None)
                tx.put("drive_gc",vid,dict(job,failures=n,retry_at=now()+min(300,5*2**min(n-1,6))))
    # Use the existing five-second maintenance rhythm; drain bursts across several passes.
    vol.next_clean=now()+(5 if jobs or expired or trash else 30)
    return not failed


def verify_volume(org,tx,*,full=True):
    paired=tx.get("drive_meta","volume")
    if not paired and not any(tx.count(k) for k in ("drive_version","drive_upload","drive_file","drive_gc",
                                                      "drive_grant","drive_bytes","drive_own","drive_pending","drive_inbox","drive_trash")):
        return
    vol=getattr(org,"drive",None)
    check(vol and paired and vol.volume_id==paired,"drive_volume_required")
    vol.check_id()
    hold=tx.get("restore","hold")
    if hold:
        check(vol.marker(".xz-point")==hold,"drive_checkpoint")
    return _verify_records(vol,tx,full)


def _verify_records(vol,tx,full):
    """Reconstruct directory, share and quota indexes without creating or reviving any rights."""
    from collections import defaultdict, Counter
    files=tx.items("drive_file")
    versions=tx.items("drive_version")
    pending=tx.items("drive_upload")
    grants=tx.items("drive_grant")
    jobs=tx.items("drive_gc")
    check(not (versions.keys() & pending.keys() or (versions.keys()|pending.keys()) & jobs.keys()),"damaged")
    check(tx.items("drive_trash")=={k:r["purge_at"] for k,r in files.items() if r["deleted"]},"damaged")
    dirs,waiting,inbox=(defaultdict(dict) for _ in range(3))
    used=Counter()
    repair={}
    seen,linked,names=set(),set(),set()
    people=tx.items("binding")
    def principal(r):
        b=people.get(r["owner"])
        check(b and r["principal"]==owner_key(dict(b,subject=r["owner"])),"damaged")
    for fid,r in files.items():
        principal(r)
        check(fid==r["id"] and r["versions"] and not (r["deleted"] and r["grants"]),"damaged")
        dirs[r["principal"]][fid]=True
        name=(r["principal"],r["folder"],r["name"].casefold())
        if not r["deleted"]:
            check(name not in names,"damaged")
            names.add(name)
        for num,vid in enumerate(r["versions"],1):
            v=versions.get(vid)
            check(v and vid not in seen and v["file"]==fid and v["principal"]==r["principal"]
                  and v["owner"]==r["owner"] and v["number"]==num and v["name"]==r["name"],"damaged")
            seen.add(vid)
        for gid in r["grants"]:
            g=grants.get(gid)
            check(g and gid==g["id"] and gid not in linked and g["file"]==fid and g["version"] in r["versions"]
                  and g["owner"]==r["owner"] and g["owner"] in g["recipients"],"damaged")
            if g.get("delivery"):
                msg=tx.get("team_item",g["delivery"])
                check(msg and not msg.get("withdrawn") and gid in msg.get("drive_links",[])
                      and all(msg[k]==g[k] for k in ("owner","team","scope","stamps","recipients")),"damaged")
            for s in g["recipients"]:
                if s!=r["owner"]:
                    inbox[s][gid]=True
            linked.add(gid)
    check(seen==set(versions) and linked==set(grants),"damaged")
    for vid,p in pending.items():
        principal(p)
        waiting[p["principal"]][vid]=True
    for bucket,expected in (("drive_own",dirs),("drive_pending",waiting),("drive_inbox",inbox)):
        check({k:v for k,v in tx.items(bucket).items() if v}==expected,"damaged")
    for bucket in (versions,pending,jobs):
        for vid,v in bucket.items():
            check(type(v["size"]) is int and 0<v["size"]<=32*BLOCK,"damaged")
            used[v["principal"]]+=v["size"]
            used["org"]+=v["size"]
            if bucket is jobs:
                continue
            count=(v["size"]+BLOCK-1)//BLOCK
            check(v["id"]==vid and len(v["blocks"])<=count and
                  (bucket is pending or len(v["blocks"])==count),"damaged")
            for n in range(len(v["blocks"])):
                if full:
                    vol.read(v,n)
                else:
                    try:
                        intact=vol.block(vid,n).stat().st_size==min(BLOCK,v["size"]-n*BLOCK)
                    except OSError:
                        intact=False
                    if not intact:
                        check(bucket is pending,"damaged")
                        repair.setdefault(vid,(v,[]))[1].append(n)
    check({k:v for k,v in tx.items("drive_bytes").items() if v}==dict(used),"damaged")
    return repair


def handle(tx, u, op, a, vol, verified=None):
    owner, s = owner_key(u), u["subject"]
    if op == "list":
        return listing(tx, u, vol)
    if op == "start":
        for old in tx.many("drive_upload", tx.get("drive_pending",owner,{})).values():
            if now() >= old["until"]:
                abandon(tx,old)
        check(len(tx.get("drive_pending", owner, {})) < 16, "pending")
        size = a["size"]
        check(type(size) is int and 0 < size <= vol.max_file, "file_size")
        name = file_name(a["name"])
        group = folder(a.get("folder", ""))
        fid = a.get("id")
        base = a.get("based_on")
        check(base is None or (fid and isinstance(base, str)), "invalid")
        if fid:
            row = tx.get("drive_file", fid)
            check(row and row["principal"] == owner and not row["deleted"])
            check(row["revision"] == a["revision"] and row["name"] == name, "stale")
            check(base is None or base in row["versions"], "source_changed")
            group = row["folder"]
        else:
            unique(tx, owner, name, group)
        key = uid()
        usage(tx, owner, size, vol)
        tx.put("drive_upload", key, dict(id=key, file=fid, name=name, folder=group, size=size, owner=s,
               principal=owner, revision=a.get("revision"), based_on=base,
               head=row["versions"][-1] if fid else None, lifecycle=row.get("lifecycle",0) if fid else 0, epoch=u["epoch"], until=now()+DAY, blocks=[]))
        index(tx, "drive_pending", owner, key)
        return dict(id=key)
    if op in {"commit", "cancel"}:
        vid = a["upload"]
        p = tx.get("drive_upload", vid)
        check(p and p["principal"] == owner)
        if op == "cancel":
            abandon(tx, p)
            return dict(id=vid)
        check(p["epoch"] == u["epoch"] and now() < p["until"], "stale")
        check(p == verified, "stale")
        count = len(p["blocks"])
        check(count == (p["size"]+BLOCK-1)//BLOCK, "incomplete")
        if p["file"]:
            row = tx.get("drive_file", p["file"])
            check(row and row["principal"] == owner and not row["deleted"], "stale")
            # Legacy uploads have no content baseline. Never infer one from a newer file.
            check((p["head"] == row["versions"][-1] and p["lifecycle"] == row.get("lifecycle",0))
                  if "head" in p else row["revision"] == p["revision"], "stale")
            p["folder"] = row["folder"]
        else:
            unique(tx, owner, p["name"], p["folder"])
            row = dict(id=uid(), principal=owner, owner=s, name=p["name"], folder=p["folder"],
                       revision=0, versions=[], grants=[], deleted=0)
            index(tx, "drive_own", owner, row["id"])
        row["versions"].append(vid)
        row["revision"] += 1
        tx.put("drive_version", vid, dict(p, file=row["id"], at=now(), number=len(row["versions"])))
        tx.put("drive_file", row["id"], row)
        tx.drop("drive_upload", vid)
        index(tx, "drive_pending", owner, vid, False)
        return dict(id=row["id"], version=vid)

    row = tx.get("drive_file", a["id"])
    check(row and row["principal"] == owner)
    if op == "info":
        check(not row["deleted"])
        versions = tx.many("drive_version", row["versions"])
        grants = tx.many("drive_grant", row["grants"])
        return dict(revision=row["revision"], publish_to=list(destinations(tx, u)),
                    versions=[dict(detail(row, versions[k]), based_on=versions[k].get("based_on"))
                              for k in reversed(row["versions"])],
                    grants=[dict(id=g["id"], version=g["version"], delivery=g.get("delivery"), team=g["team"], to=[k for k in g["recipients"] if k != s])
                            for g in grants.values()])
    check(a["revision"] == row["revision"], "stale")
    if op == "restore":
        check(row["deleted"] and now() < row["purge_at"], "stale")
        row["folder"] = folder(a.get("folder",row["folder"]))
        unique(tx, owner, row["name"], row["folder"], row["id"])
        row["deleted"] = 0
        row.pop("purge_at", None)
        tx.drop("drive_trash", row["id"])
    else:
        check(not row["deleted"])
        if op == "grant":
            check(a["version"] in row["versions"])
            # Reuse crew's confirmed audience, identity tags, group revision and membership stamps.
            g = crew.fresh(tx, s, crew.directory(tx, u), tx.items("team"), dict(a, title="云盘", intent="分享"))
            share(tx, row, g, a["version"])
        elif op == "revoke":
            drop_grant(tx, row, a["grant"])
        elif op == "trash":
            for key in row["grants"][:]:
                drop_grant(tx, row, key)
            row["lifecycle"] = row.get("lifecycle",0) + 1
            row["deleted"] = now()
            row["purge_at"] = row["deleted"] + vol.trash_days * DAY
            tx.put("drive_trash", row["id"], row["purge_at"])
        elif op == "move":
            group = folder(a["folder"])
            unique(tx, owner, row["name"], group, row["id"])
            row["folder"] = group
        else:
            check(False)
    row["revision"] += 1
    tx.put("drive_file", row["id"], row)
    return dict(id=row["id"])


def identity(tx, token):
    u = authorized(tx, token, "panel")
    check(u["domain"] == "org" and not tx.get("restore", "hold"), "stale")
    return u


def pending_block(tx, token, vid, i):
    u = identity(tx, token)
    p = tx.get("drive_upload", vid)
    check(p and p["principal"] == owner_key(u))
    check(p["epoch"] == u["epoch"] and now() < p["until"], "stale")
    check(type(i) is int and 0 <= i <= len(p["blocks"]) and i*BLOCK < p["size"], "invalid")
    return p


def upload_block(org, token, a, vol):
    check(a.get("confirm") is True)
    vid, i = a["upload"], a["index"]
    with org.db.read() as tx:
        p = pending_block(tx, token, vid, i)
    check(isinstance(a["data"], str) and len(a["data"]) <= 4*((BLOCK+2)//3), "invalid")
    try:
        raw = base64.b64decode(a["data"], validate=True)
    except (binascii.Error, ValueError):
        check(False, "invalid")
    sha = digest(raw)
    check(len(raw) == min(BLOCK, p["size"]-i*BLOCK) and sha == a["sha256"], "damaged")
    if i < len(p["blocks"]):
        check(p["blocks"][i] == sha, "conflict")
        if i not in p.get("repair",[]):
            try:
                vol.read(p, i)
            except Denied as e:
                if e.code != "damaged":
                    raise
            else:
                with org.db.read() as tx:
                    pending_block(tx,token,vid,i)
                return dict(id=vid,index=i)
    tmp = vol.stage(raw)
    try:
        with org.db.tx() as tx:
            p = pending_block(tx, token, vid, i)
            if i < len(p["blocks"]):
                check(p["blocks"][i] == sha, "conflict")
            else:
                p["blocks"].append(sha)
            # Only a pending block with the identical digest can be repaired.
            os.replace(tmp, vol.block(vid, i))
            if i in p.get("repair",[]):
                p["repair"].remove(i)
            tx.put("drive_upload", vid, p)
    finally:
        tmp.unlink(missing_ok=True)
    return dict(id=vid, index=i)


def check_upload(org, token, a, vol):
    vid = a["upload"]
    with org.db.read() as tx:
        u = identity(tx,token)
        _, previous = org.confirmation(tx,u,["collab","drive","commit"],a)
        if previous:
            return None, previous
        p = tx.get("drive_upload",vid)
        check(p and p["principal"]==owner_key(u))
        check(p["epoch"]==u["epoch"] and now()<p["until"],"stale")
        check(len(p["blocks"])==(p["size"]+BLOCK-1)//BLOCK,"incomplete")
    # Only the short final check holds the writer fence. Never publish based on the ledger alone.
    bad = []
    for i in range(len(p["blocks"])):
        try:
            vol.read(p,i)
        except Denied as e:
            if e.code!="damaged":
                raise
            bad.append(i)
    if bad:
        with org.db.tx() as tx:
            identity(tx,token)
            if tx.get("drive_upload",vid)==p:
                tx.put("drive_upload",vid,dict(p,repair=bad))
                tx.bump("drive/"+p["owner"])
        raise Denied("damaged")
    return p,None


def dispatch(org, token, a):
    vol = getattr(org, "drive", None)
    op = a.get("op")
    check(vol and isinstance(op, str) and op in READS | WRITES | {"put"}, "disabled")
    vol.check_id()
    verified = None
    if op == "commit":
        verified, prior = check_upload(org,token,a,vol)
        if prior:
            return prior["result"]
    if op == "put":
        return upload_block(org, token, a, vol)
    if op == "part":
        with org.db.read() as tx:
            _, version = access(tx, identity(tx, token), a)
        data = vol.read(version, a["index"])
        # A share might be revoked while waiting for a slow disk read.
        with org.db.read() as tx:
            access(tx, identity(tx, token), a)
        return dict(data=base64.b64encode(data).decode("ascii"), sha256=digest(data))
    with (org.db.read() if op in READS else org.db.tx()) as tx:
        u = identity(tx, token)
        if op == "grant":
            check(u["scope"] and scope(tx,u)==u["scope"], "stale")
        if op in READS:
            return handle(tx, u, op, a, vol)
        check(a.get("confirm") is True)
        parts = ["collab", "drive", op]
        _, previous = org.confirmation(tx, u, parts, a)
        if previous:
            return previous["result"]
        result = handle(tx, u, op, a, vol, verified)
        tx.bump("drive/"+u["subject"])
        return org.confirmed(tx, u, parts, a, result)
