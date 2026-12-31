"""In-process supervisor metrics. No user text, identities, secrets or prompt logging."""
from threading import Lock
from time import monotonic
from .store import now


class Activity:
    def __init__(self, names, clock=monotonic):
        self._clock=clock
        self._lock=Lock()
        self._rows={k:dict(state="starting",at=clock(),cycles=0,failures=0,consecutive=0,
                           duration_ms=None,last_success=None) for k in names}

    def record(self, name, state):
        with self._lock:
            row=self._rows[name]
            t=self._clock()
            if state in ("ok","delayed","failed","paused"):
                row["cycles"]+=1
                row["duration_ms"]=round((t-row["at"])*1000)
                if state in ("delayed","failed"):
                    row["failures"]+=1
                    row["consecutive"]+=1
                else:
                    row["consecutive"]=0
                    if state=="ok":
                        row["last_success"]=t
            row.update(state=state,at=t)

    def snapshot(self):
        with self._lock:
            t=self._clock()
            result={}
            for k,r in self._rows.items():
                age=int(t-r["at"])
                good=r["last_success"]
                result[k]=dict(state=r["state"],cycles=r["cycles"],duration_ms=r["duration_ms"],
                               failures=r["failures"],consecutive=r["consecutive"],age_s=age,
                               quiet_over_120s=age>120,success_age_s=None if good is None else int(t-good))
            return result


def backlog(tx):
    """Cheap per-org gauges, not an upstream link test or a release authorization."""
    return dict(at=now(),recovery_hold=bool(tx.get("restore","hold")),
                timeline_paused=bool(tx.get("cursor","time_paused",False)),
                queued=tx.count("temporal_pending"),failed=tx.count("temporal_fail"),
                projected=tx.count("temporal_view"),practice_pending=tx.count("practice_pending"),
                formal_graph_backlog=max(0,tx.get("epoch","outbox",0)-tx.get("cursor","neo",0)),
                graph_retries=tx.get("cursor","retry",0))


def drive_health(tx,vol=None):
    """IT counters only. No file names, subjects, paths or document content."""
    from .store import Denied
    at=now()
    pending=tx.items("drive_upload").values()
    jobs=tx.items("drive_gc").values()
    cleanup=tx.items("cleanup").values()
    active=tx.get("drive_meta","volume")
    matched=False
    if vol and active:
        try:
            vol.check_id()
            matched=vol.volume_id==active
        except (OSError,Denied):
            pass
    return dict(enabled=bool(vol),paired=matched,restore_hold=bool(tx.get("restore","hold")),
                last_recovery=tx.get("drive_meta","recovered_at"),
                used_bytes=tx.get("drive_bytes","org",0),pending=len(pending),
                expired=sum(v["until"]<=at for v in pending),repair_pending=sum(bool(v.get("repair")) for v in pending),
                cleanup_pending=len(jobs),cleanup_failed=sum(bool(j.get("failures")) for j in jobs),
                reclaim_bytes=sum(j["size"] for j in jobs),
                oldest_cleanup_s=max([0]+[at-j.get("at",at) for j in jobs]),
                read_errors=getattr(vol,"read_failures",0),last_read_error=getattr(vol,"last_failure",None),
                knowledge_reconcile=sum(j.get("state")=="reconcile" for j in cleanup),
                knowledge_pending=sum(j.get("state")=="pending" for j in cleanup))
