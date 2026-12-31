"""Offline unpacker and evidence inventory for the immutable RC.4 delivery.
No executable is loaded from the input archive. No credentials, network or live approval.
"""
from pathlib import Path, PurePosixPath
import argparse
import hashlib
import json
import os
import re
import zipfile
from io import BytesIO
from urllib.parse import urlsplit

RELEASE = "1.0.0-rc.4"
SOURCE = "83f766d0bb6bc7e39d379c54e124ec129b1b06ad"
KIT = "5e8eefba160cc758861a8ac674c8fba40d89810dd095ea99dcb63601927507ff"
CONFIG = ("weknora_image_digest", "parser_version", "embedding_id", "embedding_dimension", "restore_point")
GATES = ("managed_environment", "it_identity", "network_policy", "wk_membership",
         "graph_apoc", "database_recovery", "signed_distribution", "model_clearance")
FIELDS = CONFIG + GATES


def require(ok, error):
    if not ok:
        raise ValueError(error)


def checksum(data):
    return hashlib.sha256(data).hexdigest()


def check_kit(path):
    raw = Path(path).read_bytes()
    require(checksum(raw) == KIT, "kit_digest")
    files, manifests = {}, {}
    with zipfile.ZipFile(BytesIO(raw)) as z:
        release = json.loads(z.read("release.json"))
        require(release["source_inventory"] == SOURCE and not release["source_dirty"], "source")
        for name, info in json.loads(z.read("packages.json")).items():
            data = z.read(name)
            require(checksum(data) == info["sha256"] and info["bytes"] == len(data), "package")
            with zipfile.ZipFile(BytesIO(data)) as role:
                content = {k: role.read(k) for k in role.namelist()}
                meta = json.loads(content["release.json"])
                require(meta["release_id"] == RELEASE and meta["source_inventory"] == SOURCE, "version")
                require(len(content) == info["count"] == len(role.namelist()), "count")
                for k, digest in meta["files"].items():
                    require(k not in manifests and digest == checksum(content[k]), "manifest")
                    manifests[k] = digest
                files[meta["role"]] = content
        require(manifests == release["files"] and len(manifests) == 59, "inventory")
        require(set(files) == {"server", "terminal"}, "roles")
        require(set(json.loads(files["server"]["site.json"])["evidence"]) == set(FIELDS), "site")
        files["terminal"]["terminal.lock"] = z.read("terminal.lock")
        require(len([l for l in z.read("terminal.lock").splitlines() if b"==" in l]) == 6, "lock")
    return files


def terminal_settings(server, device, workspace="desk"):
    url = urlsplit(server)
    require(url.scheme == "https" and url.hostname and not url.username and not url.password and
            not url.path and not url.query and not url.fragment and "@" not in server and
            not re.search(r'[\s\\?#]', server) and url.hostname != "xingzhou.example.invalid", "https_origin")
    require(url.port is None or 0 < url.port < 65536, "port")
    for value in (device, workspace):
        require(re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", value) and value != "IT-DEVICE", "device_or_workspace")
    return dict(server=server, device=device, workspace=workspace)


def emit(path, obj):
    with Path(path).open("x", encoding="utf8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")


def prepare(kit, role, target, settings=None):
    files = check_kit(kit)[role]
    if settings is not None:
        require(role == "terminal", "terminal_only")
        settings = terminal_settings(**settings)
    root = Path(target)
    root.mkdir(mode=0o700, exist_ok=False)
    for name, data in files.items():
        p = PurePosixPath(name)
        require(not p.is_absolute() and ".." not in p.parts and not re.search(r"[:\\]", name), "unsafe_name")
        path = root.joinpath(*p.parts)
        path.parent.mkdir(exist_ok=True, parents=True)
        with path.open("xb") as f:
            f.write(data)
    if settings is not None:
        emit(root/"workstation.json", settings)
    return verify_copy(kit, role, root)


def verify_copy(kit, role, root):
    files = check_kit(kit)[role]
    for name, data in files.items():
        local = Path(root)/name
        require(local.is_file() and not local.is_symlink() and local.read_bytes() == data, "copy_changed")
    return dict(role=role, files=len(files), release=RELEASE, source=SOURCE, matched=True,
                dependencies_installed="not_assessed", signed="not_assessed", employee_release=False)


def template():
    return dict(release=RELEASE, kit_sha256=KIT, site_id="", vector_store_dimension=None,
                records={k: dict(value=None, owner_ref="", proof_ref="", checked_at="", result="pending")
                         for k in FIELDS})


def assess(report):
    from datetime import datetime, timezone
    require(report["release"] == RELEASE and report["kit_sha256"] == KIT, "wrong_release")
    records = report["records"]
    require(set(records) == set(FIELDS), "fields")
    def ref(t):
        return isinstance(t, str) and re.fullmatch(r"[\w.-]{1,100}", t) and t not in ("TBD","unknown","pending")
    missing, failed = [], []
    for k in FIELDS:
        r = records[k]
        v = r["value"]
        if k == "embedding_dimension":
            ok = type(v) is int and v > 0 and type(report.get("vector_store_dimension")) is int and v == report["vector_store_dimension"]
        elif k == "weknora_image_digest":
            ok = bool(isinstance(v,str) and re.fullmatch("sha256:[a-f0-9]{64}",v))
        elif k in GATES:
            ok = v is True
        else:
            ok = isinstance(v,str) and bool(re.fullmatch(r"[\w./:+-]{1,160}",v)) and v not in ("TBD","unknown","pending")
        try:
            d = datetime.fromisoformat(r["checked_at"])
            valid = d.tzinfo is not None and d <= datetime.now(timezone.utc)
        except (TypeError, ValueError):
            valid = False
        if r["result"] == "failed":
            failed.append(k)
        elif not (ok and valid and ref(report["site_id"]) and ref(r["owner_ref"]) and ref(r["proof_ref"])
                  and r["result"] == "verified"):
            missing.append(k)
    return dict(release=RELEASE, incomplete=missing, failed=failed, ready_for_review=not (missing or failed),
                employee_release=False, scope="record completeness only")


def main():
    p = argparse.ArgumentParser()
    s = p.add_subparsers(dest="cmd", required=True)
    for name in ("prepare", "check"):
        c = s.add_parser(name)
        c.add_argument("kit", type=Path)
        c.add_argument("role", choices=["terminal","server"])
        c.add_argument("target", type=Path)
        if name == "prepare":
            c.add_argument("--server")
            c.add_argument("--device")
            c.add_argument("--workspace", default="desk")
    for name in ("template", "assess"):
        s.add_parser(name).add_argument("record",type=Path)
    a = p.parse_args()
    if a.cmd == "template":
        emit(a.record,template())
        return 0
    if a.cmd == "assess":
        result = assess(json.loads(a.record.read_bytes()))
    elif a.cmd == "check":
        result = verify_copy(a.kit,a.role,a.target)
    else:
        settings = terminal_settings(a.server,a.device,a.workspace) if a.device or a.server else None
        result = prepare(a.kit,a.role,a.target,settings)
    print(json.dumps(result,ensure_ascii=False))
    return 2 if result.get("ready_for_review") is False else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, KeyError, TypeError, OSError, zipfile.BadZipFile) as error:
        print("delivery_failed",type(error).__name__)
        raise SystemExit(1)
