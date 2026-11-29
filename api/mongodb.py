"""Optional MongoDB Atlas metadata/event mirror; not an atomic worker queue."""
from __future__ import annotations
import os,uuid
from datetime import datetime,timezone
from typing import Any
try:
 from pymongo import MongoClient,ASCENDING,DESCENDING
except ImportError:
 MongoClient=None;ASCENDING=1;DESCENDING=-1

class MongoJobMetadata:
 def __init__(self,uri:str|None=None,database:str|None=None):
  if MongoClient is None:raise ImportError("pymongo is required to use MongoJobMetadata.")
  uri=uri or os.getenv("MONGODB_URI")
  if not uri:raise ValueError("MONGODB_URI is required")
  self.client=MongoClient(uri,serverSelectionTimeoutMS=int(os.getenv("CDCI_MONGODB_TIMEOUT_MS","5000")),connectTimeoutMS=5000);self.db=self.client[database or os.getenv("MONGODB_DATABASE","cdci")];self.jobs=self.db["jobs"];self.events=self.db["job_events"]
  try:
   self.jobs.create_index([("job_id",ASCENDING)],unique=True);self.jobs.create_index([("owner_id",ASCENDING),("created_at",DESCENDING)]);self.jobs.create_index([("idempotency_key",ASCENDING)],unique=True,sparse=True);self.events.create_index([("job_id",ASCENDING),("event_id",ASCENDING)],unique=True)
  except Exception:pass
 def close(self):
  try:self.client.close()
  except Exception:pass
 def ping(self)->bool:return self.client.admin.command("ping").get("ok")==1
 def upsert_job(self,job:dict[str,Any])->None:
  if not job or "job_id" not in job:return
  doc={k:v for k,v in job.items() if k!="_id"}
  self.jobs.replace_one({"job_id":job["job_id"]},doc,upsert=True)
 def get_job(self,job_id:str)->dict[str,Any]|None:return self.jobs.find_one({"job_id":job_id},{"_id":0})
 def list_jobs(self,owner_id:str,limit:int=25)->list[dict[str,Any]]:return list(self.jobs.find({"owner_id":owner_id},{"_id":0}).sort("created_at",DESCENDING).limit(limit))
 def append_event(self,job_id:str,event:str,**fields:Any)->None:self.events.insert_one({"job_id":job_id,"event_id":uuid.uuid4().hex,"event":event,"created_at":datetime.now(timezone.utc).isoformat(),**fields})

_mongo_instance:MongoJobMetadata|None=None
def get_mongo_metadata()->MongoJobMetadata|None:
 global _mongo_instance
 if not os.getenv("MONGODB_URI"):return None
 try:
  if _mongo_instance is None:
   _mongo_instance=MongoJobMetadata()
  return _mongo_instance
 except Exception:return None
