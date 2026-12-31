"""Independent directory for a managed organization. Only IT provisions or resets identities."""
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from .membership import grant
from .store import check, digest, now

hasher=PasswordHasher()
_dummy=hasher.hash(digest(now()))


def normalize(name):
    check(isinstance(name,str) and 1<=len(name.strip())<=80 and name.isprintable())
    return name.strip().casefold()


def provision(db,subject,name,device,*,password=None,enabled=True):
    """IT verifies a device transfer or recovery out of band. Never reassign a subject."""
    user=normalize(name)
    check(isinstance(device,str) and 0<len(device)<=128 and type(enabled) is bool)
    if password is not None:
        check(isinstance(password,str) and 12<=len(password)<=256)
        encoded=hasher.hash(password)
    with db.tx() as tx:
        b=tx.get("binding",subject)
        check(b and not tx.get("restore","hold") and (b["enabled"] or not enabled))
        account=tx.get("account",subject,{})
        check(account or password is not None)
        check(tx.get("login",user,subject)==subject,"conflict")
        if account:
            tx.drop("login",account["name"])
            if password is not None or account["device"]!=device:
                # Invalidate every role of every old login, not the business membership.
                tx.bump("credentials/"+subject)
        if not enabled:
            grant(tx,subject,b,False)
        tx.put("login",user,subject)
        tx.put("account",subject,dict(name=user,device=device,enabled=enabled,
               verifier=encoded if password is not None else account["verifier"],revision=account.get("revision",0)+1))
        tx.put("account_history",digest([subject,account.get("revision",0)]),
               dict(subject=subject,at=now(),reset=password is not None,enabled=enabled,device_changed=device!=account.get("device")))


def authenticate(db,name,password,device):
    user=normalize(name)
    check(isinstance(password,str) and len(password)<=256)
    with db.read() as tx:
        subject=tx.get("login",user)
        account=tx.get("account",subject,{}) if subject else {}
        check(not tx.get("restore","hold") and tx.get("attempt",user,{}).get("after",0)<=now(),"locked")
    try:
        ok=hasher.verify(account.get("verifier",_dummy),password)
    except VerificationError:
        ok=False
    with db.tx() as tx:
        if subject and account==tx.get("account",subject) and subject==tx.get("login",user):
            b=tx.get("binding",subject)
            attempts=tx.get("attempt",user,{})
            if ok and account["device"]==device and account["enabled"] and b["enabled"] and attempts.get("after",0)<=now():
                tx.drop("attempt",user)
                return subject,b["epoch"],account["revision"]
            n=attempts.get("count",0)+1
            tx.put("attempt",user,dict(count=n,after=now()+min(300,2**min(9,n-5)) if n>=5 else 0))
    check(False,"login_failed")
