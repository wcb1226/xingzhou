"""Check the current source snapshot without launching application code."""
from pathlib import Path, PurePosixPath
import json, hashlib
root=Path(__file__).resolve().parent
files=json.loads((root/'SOURCE.json').read_bytes())['files']
for n,h in files.items():
    p=root/n
    if (PurePosixPath(n).is_absolute() or '..' in n.split('/') or ':' in n or chr(92) in n
        or p.is_symlink() or not p.resolve().is_relative_to(root) or not p.is_file()
        or hashlib.sha256(p.read_bytes()).hexdigest()!=h):
        raise SystemExit('Mismatch: '+n)
print('Verified',len(files),'listed RC.15 files. This is not a release approval.')
