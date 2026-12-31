"""Extract the release-pinned desktop runtime beside a fresh terminal, or compare the complete tree."""
from io import BytesIO
import hashlib,json,zipfile
from pathlib import Path,PurePosixPath

def office(kit,root,manifest,install=False):
    spec=json.loads(manifest)
    target=Path(root)/"primary-runtime"
    file=Path(kit).resolve().parent/spec["file"]
    if file.is_symlink() or not file.is_file() or file.stat().st_size!=spec["bytes"]:
        raise ValueError("desktop_asset")
    payload=file.read_bytes()
    if hashlib.sha256(payload).hexdigest()!=spec["sha256"]:
        raise ValueError("desktop_digest")
    if install:
        target.mkdir(exist_ok=False)
    if not target.is_dir() or target.is_symlink() or target.is_junction():
        raise ValueError("desktop_target")
    with zipfile.ZipFile(BytesIO(payload)) as z:
        names=set(z.namelist())
        if len(names)!=spec["files"] or len(z.namelist())!=len(names):
            raise ValueError("desktop_count")
        if not install:
            current=set()
            for item in target.rglob("*"):
                if item.is_symlink() or item.is_junction():
                    raise ValueError("desktop_link")
                if item.is_file():
                    current.add(item.relative_to(target).as_posix())
            if names!=current:
                raise ValueError("desktop_inventory")
        for name in sorted(names):
            rel=PurePosixPath(name)
            if rel.is_absolute() or ".." in rel.parts or "\\" in name or ":" in name:
                raise ValueError("desktop_path")
            path=target.joinpath(*rel.parts)
            if install:
                path.parent.mkdir(exist_ok=True,parents=True)
                with path.open("xb") as f:
                    f.write(z.read(name))
            elif path.read_bytes()!=z.read(name):
                raise ValueError("desktop_file")
    return spec["files"]
