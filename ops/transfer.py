"""IT-controlled file boundary outside DSH. A manifest entry is supplied by the approval service."""
from pathlib import Path
from organization.store import check, digest, now


def transfer(rule, source_root, destination_root, user, domain, epoch, operation, overwrite_digest=None):
    check(operation in ("import","export") and rule["operation"]==operation and rule["epoch"]==epoch
          and rule["subject"]==user and rule["domain"]==domain and rule["expires"]>now())
    def path(root,name):
        root=Path(root).resolve(strict=True)
        p=root/name
        check(not p.is_symlink() and p.resolve().is_relative_to(root) and p.parent.resolve()==root)
        check(p.name==name and ":" not in name and name not in ("",".",".."))
        return p
    src, dst=path(source_root,rule["name"]),path(destination_root,rule["output"])
    check(src.is_file() and src.suffix.lower() in rule["types"] and dst.suffix.lower()==src.suffix.lower())
    data=src.read_bytes()
    check(digest(data)==rule["digest"] and rule["approval"])
    if dst.exists():
        check(operation=="export" and overwrite_digest and rule.get("replace")==overwrite_digest
              and digest(dst.read_bytes())==overwrite_digest,"conflict")
        from tempfile import NamedTemporaryFile
        with NamedTemporaryFile(dir=dst.parent,delete=False) as tmp:
            tmp.write(data)
        check(digest(dst.read_bytes())==overwrite_digest,"conflict")
        Path(tmp.name).replace(dst)
    else:
        with dst.open("xb") as f:
            f.write(data)
    return digest(dst.read_bytes())
