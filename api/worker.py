"""Single-host worker with lease-loss signalling and fenced completion."""
from __future__ import annotations
import json, logging, os, socket, sqlite3, threading, time, uuid
from pathlib import Path
from typing import Any
from dotenv import load_dotenv
from api.store import JobStore, LeaseLost
from api.workflow import build_cloud_review_graph, build_graph
ROOT=Path(__file__).resolve().parents[1]
load_dotenv(ROOT/".env",override=False)
RUNTIME=Path(os.getenv("CDCI_RUNTIME_DIR",ROOT/"runtime")).resolve();RUNTIME.mkdir(parents=True,exist_ok=True)
WORKER_ID=f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:8]}"
LOG=logging.getLogger("cdci.worker")
class LeaseGuard:
 def __init__(self,store,job_id,token,lease):
  self.store,self.job_id,self.token,self.lease=store,job_id,token,lease
  self.stop=threading.Event();self.lost=threading.Event()
  self.thread=threading.Thread(target=self._run,daemon=True)
 def _run(self):
  while not self.stop.wait(max(2,min(10,self.lease//3))):
   if not self.store.heartbeat(self.job_id,WORKER_ID,self.lease,self.token):
    self.lost.set();LOG.error("Lost lease for %s",self.job_id);return
 def start(self):self.thread.start()
 def close(self):self.stop.set();self.thread.join(timeout=3)
 def assert_owned(self):
  if self.lost.is_set() or not self.store.owns_lease(self.job_id,WORKER_ID,self.token):
   self.lost.set();raise LeaseLost(f"Lease lost for {self.job_id}")
def _build_graph():
 connection=sqlite3.connect(RUNTIME/"langgraph-checkpoints.sqlite3",timeout=30,check_same_thread=False)
 from langgraph.checkpoint.sqlite import SqliteSaver
 saver=SqliteSaver(connection);saver.setup()
 return build_graph(saver),build_cloud_review_graph(saver),connection
def run_once(store:JobStore,graph:Any,review_graph:Any|None=None)->bool:
 lease=int(os.getenv("CDCI_WORKER_LEASE_SECONDS","1800"));item=store.claim_next(WORKER_ID,lease)
 if item is None:return False
 job_id=item["job_id"];token=item["lease_token"];workspace=Path(item["workspace"]).resolve()
 guard=LeaseGuard(store,job_id,token,lease);guard.start()
 try:
  payload=workspace/"worker_payload.json"
  if not payload.is_file():raise FileNotFoundError("Worker payload missing")
  state=json.loads(payload.read_text(encoding="utf-8"))
  # The workflow runs in this process; its stage runner and nested extraction
  # subprocesses inherit this lease identity to fence every persisted event.
  os.environ["CDCI_WORKER_ID"]=WORKER_ID
  os.environ["CDCI_LEASE_TOKEN"]=str(token)
  store.event_if_owned(job_id,WORKER_ID,token,"job.started",attempt=item["attempts"])
  guard.assert_owned()
  phase=state.get("workflow_phase","initial")
  active_graph=review_graph if phase=="initial" and review_graph is not None else graph
  result=active_graph.invoke(state,config={"configurable":{"thread_id":f"{job_id}:{phase}"},"recursion_limit":40})
  guard.assert_owned()
  artifacts=sorted(str(p.relative_to(workspace)).replace("\\","/") for p in workspace.rglob("*")
                   if p.is_file() and p.name!="worker_payload.json")
  if phase=="initial" and review_graph is not None:
   store.finish(job_id,WORKER_ID,"awaiting_cloud_review",lease_token=token,
    message="Revision clouds are ready for review. Open Step 2C, adjust if needed, then save to continue.",
    workflow_phase="awaiting_cloud_review",pair_evals=result.get("pair_evals",[]),artifacts=artifacts,
    _terminal_event="cloud_review.requested",
    _terminal_fields={"worker_id":WORKER_ID,"artifact_count":len(artifacts),"lease_token":token})
  else:
   store.finish(job_id,WORKER_ID,"completed",lease_token=token,message="Workflow completed",
    pair_evals=result.get("pair_evals",[]),artifacts=artifacts,extraction_scope=result.get("extraction_scope"),
    _terminal_event="job.completed",
    _terminal_fields={"worker_id":WORKER_ID,"artifact_count":len(artifacts),"lease_token":token})
 except LeaseLost:LOG.warning("Stale worker abandoning job %s",job_id)
 except Exception as exc:
  LOG.exception("Job %s failed",job_id)
  try:
   guard.assert_owned();retrying=item["attempts"]<int(os.getenv("CDCI_JOB_MAX_ATTEMPTS","2"))
   terminal="job.retry_queued" if retrying else "job.failed"
   store.finish(job_id,WORKER_ID,"queued" if retrying else "failed",lease_token=token,
    message=str(exc),retrying=retrying,_terminal_event=terminal,
    _terminal_fields={"attempt":item["attempts"],"error_type":type(exc).__name__,
                      "error":str(exc),"lease_token":token})
  except LeaseLost:LOG.warning("Lease lost while handling failure for %s",job_id)
 finally:
  guard.close()
  os.environ.pop("CDCI_WORKER_ID",None)
  os.environ.pop("CDCI_LEASE_TOKEN",None)
 return True
def main():
 logging.basicConfig(level=os.getenv("LOG_LEVEL","INFO"))
 try:
  from api.telemetry import configure_telemetry,instrument_genai
  configure_telemetry();instrument_genai()
 except Exception:pass
 store=JobStore(RUNTIME/"jobs.sqlite3");graph,review_graph,connection=_build_graph()
 poll=float(os.getenv("CDCI_WORKER_POLL_SECONDS","2"));LOG.warning("Worker %s started",WORKER_ID)
 try:
  while True:
   if not run_once(store,graph,review_graph):time.sleep(poll)
 except KeyboardInterrupt:LOG.warning("Worker stopping")
 finally:connection.close()
if __name__=="__main__":main()
