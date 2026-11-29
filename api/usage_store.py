"""Local SQLite usage ledger with optional MongoDB Atlas persistence."""
from __future__ import annotations
import json,os,sqlite3,uuid
from datetime import datetime,timezone
from pathlib import Path
from typing import Any
from dotenv import load_dotenv
ROOT=Path(__file__).resolve().parents[1];load_dotenv(ROOT/".env",override=False)
def _db_path():
 root=Path(os.getenv("CDCI_RUNTIME_DIR",ROOT/"runtime")).resolve();root.mkdir(parents=True,exist_ok=True);return root/"usage.sqlite3"
def record_usage(record:dict[str,Any])->None:
 row={**record,"usage_id":uuid.uuid4().hex,"created_at":datetime.now(timezone.utc).isoformat()};uri=os.getenv("MONGODB_URI")
 if uri:
  try:
   from pymongo import MongoClient
   with MongoClient(uri,serverSelectionTimeoutMS=int(os.getenv("CDCI_MONGODB_TIMEOUT_MS","4000"))) as client:client[os.getenv("MONGODB_DATABASE","cdci")]["model_usage"].insert_one(row);return
  except Exception:pass
 with sqlite3.connect(_db_path()) as db:
  db.execute("CREATE TABLE IF NOT EXISTS model_usage(usage_id TEXT PRIMARY KEY,created_at TEXT NOT NULL,job_id TEXT,stage TEXT,model TEXT,record TEXT NOT NULL)");db.execute("INSERT INTO model_usage VALUES(?,?,?,?,?,?)",(row["usage_id"],row["created_at"],row.get("job_id"),row.get("stage"),row.get("model"),json.dumps(row)));db.commit()
def usage_summary(job_id:str|None=None)->dict[str,Any]:
 rows=[];uri=os.getenv("MONGODB_URI")
 if uri:
  try:
   from pymongo import MongoClient
   with MongoClient(uri,serverSelectionTimeoutMS=int(os.getenv("CDCI_MONGODB_TIMEOUT_MS","4000"))) as client:rows=list(client[os.getenv("MONGODB_DATABASE","cdci")]["model_usage"].find({"job_id":job_id} if job_id else {},{"_id":0}))
  except Exception:rows=[]
 if not rows and _db_path().exists():
  with sqlite3.connect(_db_path()) as db:
   db.row_factory=sqlite3.Row
   try:
    q="SELECT record FROM model_usage"+(" WHERE job_id=?" if job_id else "");rows=[json.loads(x["record"]) for x in db.execute(q,(job_id,) if job_id else ()).fetchall()]
   except sqlite3.OperationalError:pass
 out={"requests":len(rows),"input_tokens":0,"output_tokens":0,"thought_tokens":0,"cached_tokens":0,"total_tokens":0,"estimated_cost_usd":0.0,"priced_requests":0}
 for row in rows:
  for k in ("input_tokens","output_tokens","thought_tokens","cached_tokens","total_tokens"):out[k]+=int(row.get(k) or 0)
  if row.get("estimated_cost_usd") is not None:out["estimated_cost_usd"]+=float(row["estimated_cost_usd"]);out["priced_requests"]+=1
 if not out["priced_requests"]:out["estimated_cost_usd"]=None
 return out
