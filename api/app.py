"""FastAPI ingress and local API. Production identity/storage requires adapters."""
from __future__ import annotations
import asyncio,json,os,re,uuid
from pathlib import Path
from typing import Optional
from fastapi import Depends,FastAPI,File,Form,Header,HTTPException,UploadFile,Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse,StreamingResponse,Response
from dotenv import load_dotenv
from api.store import JobStore
from api.security import require_api_key
from api.metrics import render_metrics
from api.schemas import CloudReviewSubmission, ReviewDecision
from api.cloud_review import editor_data, editor_html, save_approval
from api.stage_insights import collect_stage_insights
from api.upload_validation import validate_upload
ROOT=Path(__file__).resolve().parents[1]
load_dotenv(ROOT/".env",override=False)
RUNTIME=Path(os.getenv("CDCI_RUNTIME_DIR",ROOT/"runtime")).resolve();RUNTIME.mkdir(parents=True,exist_ok=True)
STORE=JobStore(RUNTIME/"jobs.sqlite3");MAX_UPLOAD=int(os.getenv("CDCI_MAX_UPLOAD_BYTES",str(50*1024*1024)))
ALLOWED_DRAWINGS={".pdf",".png",".jpg",".jpeg",".tif",".tiff"}
ARTIFACT_ALLOWLIST={"final_tags.xlsx","final_hierarchy.xlsx","hierarchy_viewer.html","hierarchy_graph.html",
 "hierarchy_validation_report.xlsx","eval_coverage_report.json","final_tags_vs_annexure4.xlsx","human_review_queue.json","audit_log.json","step8_routing_summary.json",
 "overlay_v2.jpg","overlay_approved.jpg","cloud_mask_approved.png","approved_clouds.json",
 "stages/5a_detection_overview.jpg","stages/sow_detected_overview.jpg","stages/sow_filtered_overview.jpg",
 "stages/dup_detected_overview.jpg","stages/dup_filtered_overview.jpg","stages/manifest.json"}
PREVIEW_ALLOWLIST={"input_drawing_enhanced_binary.png","overlay_v2.jpg","overlay_approved.jpg",
 "stages/5a_detection_overview.jpg","stages/sow_detected_overview.jpg","stages/sow_filtered_overview.jpg",
 "stages/dup_detected_overview.jpg","stages/dup_filtered_overview.jpg"}
app=FastAPI(title="CDCI Drawing Intelligence API",version="0.3.0")
app.add_middleware(CORSMiddleware,allow_origins=[x.strip() for x in os.getenv("CDCI_CORS_ORIGINS","http://localhost:3000").split(",") if x.strip()],
 allow_credentials=True,allow_methods=["GET","POST"],allow_headers=["Content-Type","X-API-Key","Idempotency-Key","Last-Event-ID"])
def _safe_name(name:str)->str:return re.sub(r"[^A-Za-z0-9._-]","_",Path(name or "upload").name)[:120] or "upload"
async def _save_upload(file:UploadFile,destination:Path,allowed:set[str],max_bytes:int):
 suffix=Path(file.filename or "").suffix.lower()
 if suffix not in allowed:raise HTTPException(415,f"Unsupported file type: {suffix or 'none'}")
 total=0;destination.parent.mkdir(parents=True,exist_ok=True)
 with destination.open("wb") as out:
  while chunk:=await file.read(1024*1024):
   total+=len(chunk)
   if total>max_bytes:
    out.close()
    destination.unlink(missing_ok=True);raise HTTPException(413,"Upload exceeds configured size limit")
   out.write(chunk)
 if total>max_bytes:
  destination.unlink(missing_ok=True);raise HTTPException(413,"Upload exceeds configured size limit")
 if total==0:destination.unlink(missing_ok=True);raise HTTPException(400,"Uploaded file is empty")
 try:validate_upload(destination,suffix,allowed)
 except ValueError as exc:destination.unlink(missing_ok=True);raise HTTPException(415,str(exc)) from exc
 if os.getenv("CDCI_CLAMAV_MODE","disabled").lower()=="required":
  import shutil,subprocess
  binary=shutil.which(os.getenv("CDCI_CLAMAV_BINARY","clamscan"))
  if not binary:destination.unlink(missing_ok=True);raise HTTPException(503,"Required malware scanner is unavailable.")
  try:scan=subprocess.run([binary,"--no-summary",str(destination)],capture_output=True,text=True,timeout=120)
  except Exception as exc:destination.unlink(missing_ok=True);raise HTTPException(503,"Malware scan could not run.") from exc
  if scan.returncode!=0:destination.unlink(missing_ok=True);raise HTTPException(415,"Upload rejected by malware scan.")
 return total
def _resolve_job(job_id:str,principal:str):
 job=STORE.get(job_id)
 if job is None or job.get("owner_id")!=principal:raise HTTPException(404,"Job not found")
 return job
@app.get("/api/health")
def health():return {"status":"ok","service":"cdci-api","queue":"sqlite"}
@app.get("/api/metrics",dependencies=[Depends(require_api_key)])
def metrics():return Response(render_metrics(STORE.list(500),STORE.queue_stats()),media_type="text/plain; version=0.0.4")
@app.post("/api/jobs",status_code=202)
async def create_job(drawing:UploadFile=File(...),register:Optional[UploadFile]=File(None),sow:Optional[UploadFile]=File(None),
 workers:int=Form(1),idempotency_key:Optional[str]=Header(default=None,alias="Idempotency-Key"),principal:str=Depends(require_api_key)):
 if not (os.getenv("GEMINI_KEY") or os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")):raise HTTPException(400,"Set GEMINI_KEY on the worker environment.")
 if not drawing.filename:raise HTTPException(400,"A drawing file is required.")
 if idempotency_key and len(idempotency_key)>200:raise HTTPException(400,"Idempotency-Key is too long.")
 job_id=uuid.uuid4().hex;workspace=(RUNTIME/"jobs"/job_id).resolve();upload_dir=workspace/"uploads"
 upload_dir.mkdir(parents=True,exist_ok=False);drawing_path=upload_dir/("drawing__"+_safe_name(drawing.filename))
 try:
  await _save_upload(drawing,drawing_path,ALLOWED_DRAWINGS,MAX_UPLOAD)
  register_default=ROOT/"ANNEXURE-4_4224-MGDV-6-50-2004-001-C.xlsx";sow_default=ROOT/"ANNEXURE-2_CDC-SYMBOLS_USED_AND_NOT_USED.xlsx"
  if register is not None:
   register_path=upload_dir/("register__"+_safe_name(register.filename or "register.xlsx"));await _save_upload(register,register_path,{".xlsx",".xlsm"},MAX_UPLOAD)
  else:register_path=register_default
  if sow is not None:
   sow_path=upload_dir/("sow__"+_safe_name(sow.filename or "scope.xlsx"));await _save_upload(sow,sow_path,{".xlsx",".xlsm"},MAX_UPLOAD)
  else:sow_path=sow_default
  if not register_path.is_file():raise HTTPException(400,"Upload Annexure-4 register; repository default is missing.")
  if not sow_path.is_file():raise HTTPException(400,"Upload SOW workbook; repository default is missing.")
  state={"job_id":job_id,"workspace":str(workspace),"drawing_path":str(drawing_path),"register_path":str(register_path),
    "sow_path":str(sow_path),"workers":max(1,min(workers,8)),"pair_evals":[]}
  (workspace/"worker_payload.json").write_text(json.dumps(state),encoding="utf-8")
  job,created=STORE.create(job_id,workspace,drawing_path.name,idempotency_key,owner_id=principal)
  if not created:
   import shutil;shutil.rmtree(workspace,ignore_errors=True)
   if job.get("owner_id")!=principal:raise HTTPException(404,"Job not found")
   return {"job_id":job["job_id"],"status":job["status"],"status_url":f"/api/jobs/{job['job_id']}"}
  return {"job_id":job_id,"status":"queued","status_url":f"/api/jobs/{job_id}"}
 except Exception:
  import shutil;shutil.rmtree(workspace,ignore_errors=True);raise
@app.post("/api/jobs/batch",status_code=202)
async def create_batch_jobs(
    drawings: list[UploadFile] = File(...),
    register: Optional[UploadFile] = File(None),
    sow: Optional[UploadFile] = File(None),
    workers: int = Form(1),
    principal: str = Depends(require_api_key),
):
    """Enqueue each drawing independently and return the individual job IDs."""
    if not drawings:
        raise HTTPException(400, "At least one drawing is required.")
    max_files = int(os.getenv("CDCI_BATCH_MAX_FILES", "50"))
    if len(drawings) > max_files:
        raise HTTPException(413, f"Batch exceeds CDCI_BATCH_MAX_FILES ({max_files}).")
    if not (os.getenv("GEMINI_KEY") or os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")):
        raise HTTPException(400, "Set GEMINI_KEY on the API worker.")

    register_default = ROOT / "ANNEXURE-4_4224-MGDV-6-50-2004-001-C.xlsx"
    sow_default = ROOT / "ANNEXURE-2_CDC-SYMBOLS_USED_AND_NOT_USED.xlsx"
    output = []
    for drawing in drawings:
        if not drawing.filename:
            raise HTTPException(400, "Every batch item must have a filename.")
        if register is not None and not register.filename:
            raise HTTPException(400, "Register upload must have a filename.")
        if sow is not None and not sow.filename:
            raise HTTPException(400, "SOW upload must have a filename.")
        job_id = uuid.uuid4().hex
        workspace = (RUNTIME / "jobs" / job_id).resolve()
        upload_dir = workspace / "uploads"
        upload_dir.mkdir(parents=True, exist_ok=False)
        drawing_path = upload_dir / ("drawing__" + _safe_name(drawing.filename))
        try:
            await _save_upload(drawing, drawing_path, ALLOWED_DRAWINGS, MAX_UPLOAD)
            if register is not None:
                await register.seek(0)
                register_path = upload_dir / ("register__" + _safe_name(register.filename or "register.xlsx"))
                await _save_upload(register, register_path, {".xlsx", ".xlsm"}, MAX_UPLOAD)
            else:
                register_path = register_default
            if sow is not None:
                await sow.seek(0)
                sow_path = upload_dir / ("sow__" + _safe_name(sow.filename or "scope.xlsx"))
                await _save_upload(sow, sow_path, {".xlsx", ".xlsm"}, MAX_UPLOAD)
            else:
                sow_path = sow_default
            if not register_path.is_file() or not sow_path.is_file():
                raise HTTPException(400, "Required Annexure-4 or SOW workbook is missing.")
            state = {
                "job_id": job_id, "workspace": str(workspace),
                "drawing_path": str(drawing_path), "register_path": str(register_path),
                "sow_path": str(sow_path), "workers": max(1, min(workers, 8)),
                "pair_evals": [],
            }
            (workspace / "worker_payload.json").write_text(json.dumps(state), encoding="utf-8")
            job, created = STORE.create(job_id, workspace, drawing_path.name, owner_id=principal)
            if not created:
                raise HTTPException(409, "Batch item unexpectedly deduplicated.")
            output.append({
                "job_id": job_id, "status": "queued",
                "status_url": f"/api/jobs/{job_id}",
            })
        except Exception:
            import shutil
            shutil.rmtree(workspace, ignore_errors=True)
            raise
    return {"count": len(output), "jobs": output}


@app.get("/api/jobs")
def list_jobs(principal:str=Depends(require_api_key)):return {"jobs":STORE.list(100,owner_id=principal)}
@app.get("/api/jobs/{job_id}")
def get_job(job_id:str,principal:str=Depends(require_api_key)):return _resolve_job(job_id,principal)
@app.get("/api/jobs/{job_id}/stage-insights")
def stage_insights(job_id:str,principal:str=Depends(require_api_key)):
 job=_resolve_job(job_id,principal)
 return {"stages":collect_stage_insights(Path(job["workspace"]).resolve())}
@app.get("/api/jobs/{job_id}/events")
async def stream_events(job_id:str,request:Request,last_event_id:Optional[str]=Header(default=None,alias="Last-Event-ID"),principal:str=Depends(require_api_key)):
 _resolve_job(job_id,principal)
 try:cursor=max(0,int(last_event_id or "0"))
 except ValueError:cursor=0
 async def generate():
  nonlocal cursor
  while not await request.is_disconnected():
   rows=STORE.events_after(job_id,cursor)
   for item in rows:
    event_id=item.pop("event_id");cursor=event_id
    yield f"id: {event_id}\nevent: {item.get('event','message')}\ndata: {json.dumps(item,default=str)}\n\n"
   current=STORE.get(job_id)
   if current and current["status"] in {"completed","failed","cancelled","awaiting_cloud_review"} and not rows:
    yield "event: stream.end\ndata: {}\n\n";break
   await asyncio.sleep(0.75)
 return StreamingResponse(generate(),media_type="text/event-stream",headers={"Cache-Control":"no-cache","X-Accel-Buffering":"no"})
@app.get("/api/jobs/{job_id}/files/{filename:path}")
def download_artifact(job_id:str,filename:str,principal:str=Depends(require_api_key)):
 if filename not in ARTIFACT_ALLOWLIST:raise HTTPException(404,"Artifact not found")
 job=_resolve_job(job_id,principal)
 if job["status"]!="completed":raise HTTPException(409,"Artifacts are not ready")
 workspace=Path(job["workspace"]).resolve();target=(workspace/filename).resolve()
 if workspace not in target.parents or not target.is_file():raise HTTPException(404,"Artifact not found")
 return FileResponse(target,filename=target.name)
@app.get("/api/jobs/{job_id}/preview/{filename:path}")
def preview_artifact(job_id:str,filename:str,principal:str=Depends(require_api_key)):
 if filename not in PREVIEW_ALLOWLIST:raise HTTPException(404,"Preview not found")
 job=_resolve_job(job_id,principal);workspace=Path(job["workspace"]).resolve();target=(workspace/filename).resolve()
 if workspace not in target.parents or not target.is_file():raise HTTPException(404,"Preview not found")
 return FileResponse(target,filename=target.name)
@app.get("/api/jobs/{job_id}/cloud-review")
def cloud_review_editor(job_id:str,principal:str=Depends(require_api_key)):
 job=_resolve_job(job_id,principal)
 if job["status"]!="awaiting_cloud_review":raise HTTPException(409,"Cloud review is not awaiting approval.")
 return Response(editor_html(job_id),media_type="text/html")
@app.get("/api/jobs/{job_id}/cloud-review/data")
def cloud_review_data(job_id:str,principal:str=Depends(require_api_key)):
 job=_resolve_job(job_id,principal)
 if job["status"]!="awaiting_cloud_review":raise HTTPException(409,"Cloud review is not awaiting approval.")
 try:return editor_data(Path(job["workspace"]).resolve())[0]
 except (FileNotFoundError,ValueError) as exc:raise HTTPException(409,str(exc)) from exc
@app.get("/api/jobs/{job_id}/cloud-review/overlay")
def cloud_review_overlay(job_id:str,principal:str=Depends(require_api_key)):
 job=_resolve_job(job_id,principal)
 if job["status"]!="awaiting_cloud_review":raise HTTPException(409,"Cloud review is not awaiting approval.")
 try:return {"overlay_b64":editor_data(Path(job["workspace"]).resolve())[1]}
 except (FileNotFoundError,ValueError) as exc:raise HTTPException(409,str(exc)) from exc
@app.post("/api/jobs/{job_id}/cloud-review")
def approve_cloud_review(job_id:str,body:CloudReviewSubmission,principal:str=Depends(require_api_key)):
 job=_resolve_job(job_id,principal)
 if job["status"]!="awaiting_cloud_review":raise HTTPException(409,"Cloud review is not awaiting approval.")
 try:result=save_approval(Path(job["workspace"]).resolve(),body.model_dump())
 except (FileNotFoundError,ValueError,KeyError) as exc:raise HTTPException(422,str(exc)) from exc
 payload_path=Path(job["workspace"])/"worker_payload.json"
 state=json.loads(payload_path.read_text(encoding="utf-8"));state["workflow_phase"]="post_cloud_review"
 payload_path.write_text(json.dumps(state),encoding="utf-8")
 STORE.update(job_id,status="queued",workflow_phase="post_cloud_review",
              message="Cloud review approved. The remaining pipeline is queued.")
 STORE.event(job_id,"cloud_review.approved",reviewer=principal,cloud_count=result["cloud_count"])
 return {"status":"ok","result":result}
@app.post("/api/jobs/{job_id}/review")
def review(job_id:str,body:ReviewDecision,principal:str=Depends(require_api_key)):
 _resolve_job(job_id,principal)
 try:
  result=STORE.decide_review(job_id,body.decision_id,body.decision,body.reviewer or principal,body.note)
  return {"status":"recorded","item":result}
 except KeyError:raise HTTPException(404,"Job or review item not found")
 except FileNotFoundError as exc:raise HTTPException(409,str(exc))
 except ValueError as exc:raise HTTPException(422,str(exc))
@app.get("/api/jobs/{job_id}/usage")
def get_job_usage(job_id:str,principal:str=Depends(require_api_key)):
 _resolve_job(job_id,principal)
 from api.usage_store import usage_summary
 return {"job_id":job_id,**usage_summary(job_id)}
@app.get("/api/usage")
def get_total_usage(principal:str=Depends(require_api_key)):
 from api.usage_store import usage_summary
 return usage_summary()
