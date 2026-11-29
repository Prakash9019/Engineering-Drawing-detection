"""SQLite durable job queue for local single-host development."""
from __future__ import annotations
import json, sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

def utcnow() -> str: return datetime.now(timezone.utc).isoformat()

class LeaseLost(RuntimeError):
    """Raised when a worker attempts to mutate a job without its current lease."""

class JobStore:
    def __init__(self, database: Path):
        self.database=Path(database); self.database.parent.mkdir(parents=True,exist_ok=True)
        with self._connect() as db:
            db.execute("PRAGMA journal_mode=WAL"); db.execute("PRAGMA foreign_keys=ON")
            db.execute("""CREATE TABLE IF NOT EXISTS jobs(
             job_id TEXT PRIMARY KEY,status TEXT NOT NULL,workspace TEXT NOT NULL,input_name TEXT NOT NULL,
             created_at TEXT NOT NULL,updated_at TEXT NOT NULL,payload TEXT NOT NULL,
             lease_owner TEXT,lease_until TEXT,attempts INTEGER NOT NULL DEFAULT 0,idempotency_key TEXT UNIQUE,
             lease_token INTEGER NOT NULL DEFAULT 0,enqueued_at TEXT,claimed_at TEXT,heartbeat_at TEXT,
             owner_id TEXT NOT NULL DEFAULT 'local-demo',tenant_id TEXT NOT NULL DEFAULT 'local')""")
            cols={r["name"] for r in db.execute("PRAGMA table_info(jobs)")}
            migrations={"lease_owner":"TEXT","lease_until":"TEXT",
                "attempts":"INTEGER NOT NULL DEFAULT 0","idempotency_key":"TEXT",
                "lease_token":"INTEGER NOT NULL DEFAULT 0","enqueued_at":"TEXT",
                "claimed_at":"TEXT","heartbeat_at":"TEXT","owner_id":"TEXT NOT NULL DEFAULT 'local-demo'",
                "tenant_id":"TEXT NOT NULL DEFAULT 'local'"}
            for name,ddl in migrations.items():
                if name not in cols: db.execute(f"ALTER TABLE jobs ADD COLUMN {name} {ddl}")
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_jobs_idempotency_key ON jobs(idempotency_key) WHERE idempotency_key IS NOT NULL")
            db.execute("""CREATE TABLE IF NOT EXISTS job_events(
             id INTEGER PRIMARY KEY AUTOINCREMENT,job_id TEXT NOT NULL,created_at TEXT NOT NULL,
             payload TEXT NOT NULL,FOREIGN KEY(job_id) REFERENCES jobs(job_id))""")
            db.execute("CREATE INDEX IF NOT EXISTS idx_jobs_queue ON jobs(status,created_at)")
            db.execute("CREATE INDEX IF NOT EXISTS idx_events_job ON job_events(job_id,id)")
    @contextmanager
    def _connect(self)->Iterator[sqlite3.Connection]:
        db=sqlite3.connect(self.database,timeout=30); db.row_factory=sqlite3.Row
        try: yield db; db.commit()
        except Exception: db.rollback(); raise
        finally: db.close()
    def create(self,job_id:str,workspace:Path,input_name:str,idempotency_key:str|None=None,
               owner_id:str="local-demo",tenant_id:str="local"):
        now=utcnow(); payload={"current_step":None,"steps":[],"evals":[],"artifacts":[]}
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT job_id FROM jobs WHERE idempotency_key=?",(idempotency_key,)).fetchone() if idempotency_key else None
            existing=row["job_id"] if row else None
            if existing is None:
                db.execute("""INSERT INTO jobs(job_id,status,workspace,input_name,created_at,updated_at,payload,
                    idempotency_key,enqueued_at,owner_id,tenant_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                    (job_id,"queued",str(workspace),input_name,now,now,json.dumps(payload),
                     idempotency_key,now,owner_id,tenant_id))
        if existing: return self.get(existing),False
        self.event(job_id,"job.queued",input_name=input_name)
        res=self.get(job_id)
        try:
            from api.mongodb import get_mongo_metadata
            m=get_mongo_metadata()
            if m and res:m.upsert_job(res)
        except Exception:pass
        return res,True
    def update(self,job_id:str,status:str|None=None,**fields):
        with self._connect() as db:
            row=db.execute("SELECT payload,status FROM jobs WHERE job_id=?",(job_id,)).fetchone()
            if row is None: raise KeyError(job_id)
            payload=json.loads(row["payload"]); payload.update(fields)
            db.execute("UPDATE jobs SET status=?,payload=?,updated_at=? WHERE job_id=?",
                (status or row["status"],json.dumps(payload,default=str),utcnow(),job_id))
        try:
            from api.mongodb import get_mongo_metadata
            m=get_mongo_metadata()
            if m:
                ujob=self.get(job_id)
                if ujob:m.upsert_job(ujob)
        except Exception:pass
    def event(self,job_id:str,event:str,**fields):
        record={"event":event,"timestamp":utcnow(),**fields}
        with self._connect() as db:
            db.execute("INSERT INTO job_events(job_id,created_at,payload) VALUES(?,?,?)",
                (job_id,record["timestamp"],json.dumps(record,default=str)))
        try:
            from api.mongodb import get_mongo_metadata
            m=get_mongo_metadata()
            if m:m.append_event(job_id,event,**fields)
        except Exception:pass
        return record
    def event_if_owned(self,job_id:str,worker_id:str,lease_token:int,event:str,**fields):
        record={"event":event,"timestamp":utcnow(),**fields}
        with self._connect() as db:
            exists=db.execute("""SELECT 1 FROM jobs WHERE job_id=? AND status='running'
              AND lease_owner=? AND lease_token=? AND lease_until>?""",
              (job_id,worker_id,lease_token,utcnow())).fetchone()
            if not exists:return False
            db.execute("INSERT INTO job_events(job_id,created_at,payload) VALUES(?,?,?)",
                (job_id,record["timestamp"],json.dumps(record,default=str)))
        try:
            from api.mongodb import get_mongo_metadata
            m=get_mongo_metadata()
            if m:m.append_event(job_id,event,**fields)
        except Exception:pass
        return True
    def events_after(self,job_id:str,event_id:int=0,limit:int=250):
        with self._connect() as db:
            rows=db.execute("SELECT id,payload FROM job_events WHERE job_id=? AND id>? ORDER BY id LIMIT ?",
                (job_id,event_id,limit)).fetchall()
        out=[]
        for row in rows:
            item=json.loads(row["payload"]); item["event_id"]=row["id"]; out.append(item)
        return out
    def claim_next(self,worker_id:str,lease_seconds:int=900):
        now=datetime.now(timezone.utc); iso=now.isoformat(); until=(now+timedelta(seconds=lease_seconds)).isoformat()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("""SELECT job_id,payload,workspace,input_name,attempts,lease_token FROM jobs
              WHERE status='queued' OR (status='running' AND lease_until IS NOT NULL AND lease_until<?)
              ORDER BY created_at LIMIT 1""",(iso,)).fetchone()
            if row is None:return None
            token=int(row["lease_token"] or 0)+1
            cur=db.execute("""UPDATE jobs SET status='running',lease_owner=?,lease_until=?,attempts=attempts+1,
              updated_at=?,claimed_at=?,heartbeat_at=?,lease_token=? WHERE job_id=? AND lease_token=?
              AND (status='queued' OR (status='running' AND lease_until<?))""",
              (worker_id,until,iso,iso,iso,token,row["job_id"],row["lease_token"],iso))
            if cur.rowcount!=1:return None
            return {"job_id":row["job_id"],"payload":json.loads(row["payload"]),
              "workspace":row["workspace"],"input_name":row["input_name"],
              "attempts":row["attempts"]+1,"lease_token":token}
    def heartbeat(self,job_id:str,worker_id:str,lease_seconds:int=900,lease_token:int|None=None):
        now=datetime.now(timezone.utc); until=(now+timedelta(seconds=lease_seconds)).isoformat()
        with self._connect() as db:
            if lease_token is None:
                cur=db.execute("""UPDATE jobs SET lease_until=?,updated_at=?,heartbeat_at=?
                  WHERE job_id=? AND lease_owner=? AND status='running'""",
                  (until,utcnow(),utcnow(),job_id,worker_id))
            else:
                cur=db.execute("""UPDATE jobs SET lease_until=?,updated_at=?,heartbeat_at=?
                  WHERE job_id=? AND lease_owner=? AND lease_token=? AND status='running'""",
                  (until,utcnow(),utcnow(),job_id,worker_id,lease_token))
            return cur.rowcount==1
    def owns_lease(self,job_id:str,worker_id:str,lease_token:int):
        with self._connect() as db:
            return db.execute("""SELECT 1 FROM jobs WHERE job_id=? AND status='running'
              AND lease_owner=? AND lease_token=? AND lease_until>?""",
              (job_id,worker_id,lease_token,utcnow())).fetchone() is not None
    def finish(self,job_id:str,worker_id:str,status:str,*args,lease_token:int|None=None,**fields):
        # Token is keyword-only for compatibility with the original finish(id, owner, status, **fields).
        if args:
            raise TypeError("Pass lease_token as a keyword argument.")
        with self._connect() as db:
            row=db.execute("""SELECT payload,lease_token,lease_until FROM jobs WHERE job_id=?
              AND status='running' AND lease_owner=?""",(job_id,worker_id)).fetchone()
            if row is None or not row["lease_until"] or row["lease_until"]<=utcnow():
                raise LeaseLost(f"Worker {worker_id} no longer owns job {job_id}")
            if lease_token is not None and int(row["lease_token"])!=lease_token:
                raise LeaseLost(f"Worker {worker_id} supplied a stale lease token for job {job_id}")
            token=int(row["lease_token"])
            terminal_event=fields.pop("_terminal_event",None)
            terminal_fields=fields.pop("_terminal_fields",{})
            payload=json.loads(row["payload"]); payload.update(fields)
            now=utcnow()
            cur=db.execute("""UPDATE jobs SET status=?,payload=?,lease_owner=NULL,lease_until=NULL,updated_at=?
              WHERE job_id=? AND lease_owner=? AND lease_token=? AND lease_until>?""",
              (status,json.dumps(payload,default=str),now,job_id,worker_id,token,now))
            if cur.rowcount!=1:raise LeaseLost(f"Lease fence rejected job {job_id}")
            if terminal_event:
                record={"event":terminal_event,"timestamp":now,**terminal_fields}
                db.execute("INSERT INTO job_events(job_id,created_at,payload) VALUES(?,?,?)",
                    (job_id,now,json.dumps(record,default=str)))
        try:
            from api.mongodb import get_mongo_metadata
            m=get_mongo_metadata()
            if m:
                fjob=self.get(job_id)
                if fjob:m.upsert_job(fjob)
                if terminal_event:m.append_event(job_id,terminal_event,**terminal_fields)
        except Exception:pass
    def queue_stats(self):
        now=datetime.now(timezone.utc).timestamp()
        with self._connect() as db:
            rows=db.execute("SELECT status,enqueued_at,lease_until,heartbeat_at FROM jobs").fetchall()
        queued=[]; expired=running=0; heartbeats=[]
        for row in rows:
            if row["status"]=="queued" and row["enqueued_at"]:
                queued.append(max(0,now-datetime.fromisoformat(row["enqueued_at"]).timestamp()))
            if row["status"]=="running":
                running+=1
                if row["lease_until"] and datetime.fromisoformat(row["lease_until"]).timestamp()<now:expired+=1
                if row["heartbeat_at"]:heartbeats.append(max(0,now-datetime.fromisoformat(row["heartbeat_at"]).timestamp()))
        return {"queued":len(queued),"running":running,"expired_leases":expired,
          "oldest_queued_seconds":max(queued,default=0),"queue_wait_seconds_sum":sum(queued),
          "worker_heartbeat_age_seconds_max":max(heartbeats,default=0)}
    def get(self,job_id:str):
        with self._connect() as db: row=db.execute("SELECT * FROM jobs WHERE job_id=?",(job_id,)).fetchone()
        if row is None:return None
        result=dict(row); result["payload"]=json.loads(result["payload"])
        result["events"]=self.events_after(job_id); return result
    def list(self,limit:int=25,owner_id:str|None=None):
        with self._connect() as db:
            if owner_id:
                rows=db.execute("SELECT job_id FROM jobs WHERE owner_id=? ORDER BY created_at DESC LIMIT ?",
                    (owner_id,limit)).fetchall()
            else: rows=db.execute("SELECT job_id FROM jobs ORDER BY created_at DESC LIMIT ?",(limit,)).fetchall()
        return [j for row in rows if (j:=self.get(row["job_id"])) is not None]
    def decide_review(self,job_id:str,decision_id:str,decision:str,reviewer:str,note:str|None=None):
        if decision not in {"approve","reject","edit"}:raise ValueError("Invalid decision")
        job=self.get(job_id)
        if job is None:raise KeyError(job_id)
        path=Path(job["workspace"])/"human_review_queue.json"
        if not path.is_file():raise FileNotFoundError("Review queue not found")
        queue=json.loads(path.read_text(encoding="utf-8")); records=queue.get("items",[]) if isinstance(queue,dict) else queue
        target=next((r for r in records if str(r.get("queue_id") or r.get("candidate_id") or r.get("tag"))==decision_id),None)
        if target is None:raise KeyError(decision_id)
        target.update({"human_decision":decision,"human_reviewer":reviewer,"human_note":note or "","reviewed_at":utcnow()})
        path.write_text(json.dumps(queue,indent=2),encoding="utf-8")
        self.event(job_id,"human_review.decision",decision_id=decision_id,decision=decision,reviewer=reviewer,note=note or "")
        self.update(job_id,review_updated_at=utcnow()); return target
