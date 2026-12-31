"""Offline, operator-selected RC.6 -> RC.7 copy. Never write into the source."""
from pathlib import Path
import argparse
import hashlib
import shutil
import re
import os
import tempfile


def copy_space(parent,key):
    if not re.fullmatch("[0-9a-f]{32}",key):
        raise ValueError("expected one member/epoch/scope key")
    parent=Path(parent).resolve(strict=True)
    root=parent/key
    out=parent/"workspace-v3"
    def link(p):
        return p.is_symlink() or p.is_junction()
    if link(root) or link(out) or not root.is_dir():
        raise ValueError("unsafe member directory")
    out.mkdir(exist_ok=True)
    dest=out/key
    if dest.exists() or link(dest):
        raise FileExistsError("new generation already initialized")
    # Stop both terminals first. The old user profile and source work folders
    # stay in place, including paths already referenced in project histories.
    leaves=("dsh/storages","dsh/sessions","dsh/storage","dsh/profiles/web","agents/skills")
    stage=Path(tempfile.mkdtemp(prefix="migration-",dir=out))
    count=0
    for name in leaves:
        folder=root/name
        if any(link(p) for p in (folder,*folder.parents) if p.is_relative_to(root)):
            raise ValueError("linked directory")
        if not folder.exists():
            continue
        for path in folder.rglob("*"):
            if link(path) or not path.resolve().is_relative_to(root):
                raise ValueError("linked member data")
            if not path.is_file():
                continue
            if path.name.endswith(("-wal","-shm",".lock")):
                raise ValueError("stop DSH and checkpoint data before copying")
            target=stage/path.relative_to(root)
            target.parent.mkdir(exist_ok=True,parents=True)
            shutil.copy2(path,target)
            with path.open("rb") as a,target.open("rb") as b:
                if hashlib.file_digest(a,"sha256").digest()!=hashlib.file_digest(b,"sha256").digest():
                    raise ValueError("copy verification")
            count+=1
    if not count:
        raise ValueError("no durable member records")
    os.rename(stage,dest)
    return count


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("spaces",type=Path)
    parser.add_argument("scope_key")
    args=parser.parse_args()
    print("Verified files",copy_space(args.spaces,args.scope_key))
