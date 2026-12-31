"""One logical record per row. Exclusive governance, concurrent member receipt transactions."""
import hashlib
import json
import secrets
import time
import threading
from sqlalchemy import func, Index, text, literal_column, union
from contextlib import contextmanager
from sqlalchemy import create_engine, Column, String, Text, MetaData, Table, select, update, insert, delete

VERSION = "1.0.0-rc.15"
metadata = MetaData()
records = Table("xz_records_v1", metadata, Column("org", String(128), primary_key=True),
                Column("bucket", String(32), primary_key=True), Column("id", String(256), primary_key=True),
                Column("value", Text, nullable=False))


# Same source of truth, two expression indexes on the endpoints of a soft link.
# Older installations without these optional indexes still return identical rows.
def endpoint(dialect,n):
    return f"((value::jsonb -> 'keys') ->> {n})" if dialect=="postgresql" else f"json_extract(value, '$.keys[{n}]')"


for dialect in ("postgresql","sqlite"):
    for side in (0,1):
        Index(f"xz_rel_{dialect}_{side}",records.c.org,text(endpoint(dialect,side)),
              **{dialect+"_where":text("bucket = 'relation'")}).ddl_if(dialect=dialect)


def uid():
    return secrets.token_urlsafe(22)


def now():
    return int(time.time())


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def digest(obj):
    return hashlib.sha256(obj if isinstance(obj, bytes) else encode(obj).encode()).hexdigest()


class Denied(Exception):
    def __init__(self, code="forbidden"):
        super().__init__(code)
        self.code = code
        self.stage = "unspecified"


def check(condition, code="forbidden"):
    if not condition:
        raise Denied(code)


class Unit:
    def __init__(self, cx, org, member=None):
        self.cx, self.org, self.member = cx, org, member

    def where(self, bucket):
        return (records.c.org == self.org) & (records.c.bucket == bucket)

    def buckets(self):
        return self.cx.scalars(select(records.c.bucket).where(records.c.org==self.org).distinct()).all()

    def count(self, bucket):
        return self.cx.scalar(select(func.count()).select_from(records).where(self.where(bucket)))

    def keys(self, bucket):
        return self.cx.scalars(select(records.c.id).where(self.where(bucket))).all()

    def items(self, bucket):
        rows = self.cx.execute(select(records.c.id, records.c.value).where(self.where(bucket)).order_by(records.c.id))
        return {k: json.loads(v) for k, v in rows}

    def relations(self, versions):
        ids=list(set(versions))
        if not ids:
            return []
        ends=[literal_column(endpoint(self.cx.dialect.name,i)) for i in (0,1)]
        # Separate ranges let SQLite use both endpoint indexes rather than scanning
        # an organization's whole relation partition to satisfy an OR + ORDER BY.
        sides=[select(records.c.id,records.c.value).where(records.c.org==self.org,
               literal_column("bucket = 'relation'"),key.in_(ids)) for key in ends]
        return [json.loads(v) for _,v in sorted(self.cx.execute(union(*sides)))]

    def many(self, bucket, keys):
        keys=list(set(keys))
        out={}
        for i in range(0,len(keys),400):
            q=select(records.c.id,records.c.value).where(self.where(bucket),records.c.id.in_(keys[i:i+400]))
            out.update((k,json.loads(v)) for k,v in self.cx.execute(q))
        return out

    def insert_references(self,batch):
        if not batch:
            return
        check(self.member and all(v["member"]==self.member for _,v in batch),"shared_lock_write")
        self.cx.execute(records.insert(),[dict(org=self.org,bucket="reference",id=k,value=encode(v))
                                          for k,v in batch])

    def get(self, bucket, key, default=None):
        raw = self.cx.scalar(select(records.c.value).where(self.where(bucket), records.c.id == key))
        return json.loads(raw) if raw is not None else default

    def put(self, bucket, key, value):
        if self.member is not None:
            check(bucket in ("workspace_scope","reference","source_read","opened"),"shared_lock_write")
            if bucket in ("reference","source_read"):
                check(value["member"]==self.member)
        if bucket in ("version","approval"):
            self.bump("catalog")
        value = encode(value)
        if self.cx.dialect.name=="postgresql":
            # Reuse a single prepared shape even for large imports.
            self.cx.execute(text("INSERT INTO xz_records_v1 (org,bucket,id,value) VALUES (:o,:b,:k,:v) "
                                 "ON CONFLICT(org,bucket,id) DO UPDATE SET value=EXCLUDED.value"),
                            {"o":self.org,"b":bucket,"k":key,"v":value})
            return
        found = self.cx.execute(update(records).where(self.where(bucket), records.c.id == key).values(value=value))
        if not found.rowcount:
            self.cx.execute(insert(records).values(org=self.org, bucket=bucket, id=key, value=value))

    def drop(self, bucket, key):
        check(self.member is None,"shared_lock_write")
        if bucket in ("version","approval"):
            self.bump("catalog")
        self.cx.execute(delete(records).where(self.where(bucket), records.c.id == key))

    def bump(self, key):
        n = self.get("epoch", key, 0) + 1
        self.put("epoch", key, n)
        return n


class Store:
    def __init__(self, url, org):
        check(org and len(org) <= 128)
        # Same 15-connection ceiling as SQLAlchemy's 5+10 default. Reuse burst
        # connections instead of starting and discarding ten PG processes per poll.
        options={"pool_size":15,"max_overflow":0,"pool_use_lifo":True} if str(url).startswith("postgresql") else {}
        self.engine, self.org = create_engine(url, pool_pre_ping=True,**options), org
        check(self.engine.dialect.name in ("sqlite", "postgresql"))
        metadata.create_all(self.engine)
        self._cache={}
        self._lock=threading.Lock()

    def cached(self,key,generation,build):
        # An older transaction must not evict newer data.
        with self._lock:
            hit=self._cache.get(key)
            if hit and hit[0]==generation:
                return hit[1]
            data=build()
            if not hit or generation>hit[0]:
                self._cache[key]=(generation,data)
            return data

    @contextmanager
    def read(self):
        # No network I/O in this context. One consistent snapshot, never held across a search.
        with self.engine.connect() as cx:
            if cx.dialect.name=="sqlite":
                cx.exec_driver_sql("BEGIN")
            else:
                cx.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            try:
                view=Unit(cx,self.org)
                view.cached=self.cached
                yield view
            finally:
                cx.rollback()

    @contextmanager
    def tx(self,*,member=None):
        with self.engine.begin() as cx:
            if cx.dialect.name=="sqlite":
                cx.exec_driver_sql("BEGIN IMMEDIATE")
            else:
                key=int(digest(self.org)[:15],16)
                if member is None:
                    cx.exec_driver_sql("SELECT pg_advisory_xact_lock(%s)",(key,))
                else:
                    # All writers acquire the organization fence first. The two-int lock lives
                    # in another PG key space. A hash collision can only serialize extra readers.
                    cx.exec_driver_sql("SELECT pg_advisory_xact_lock_shared(%s)",(key,))
                    h=digest([self.org,member])
                    cx.exec_driver_sql("SELECT pg_advisory_xact_lock(%s,%s)",(int(h[:7],16),int(h[7:14],16)))
            unit=Unit(cx,self.org,member)
            if member is not None:
                unit.cached=self.cached
            yield unit
