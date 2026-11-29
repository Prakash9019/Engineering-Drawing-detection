import io
from pathlib import Path
from openpyxl import Workbook
from fastapi.testclient import TestClient
import api.app as app_module

def setup_api(tmp_path,monkeypatch):
    from api.store import JobStore
    monkeypatch.setattr(app_module,"RUNTIME",tmp_path)
    monkeypatch.setattr(app_module,"STORE",JobStore(tmp_path/"jobs.sqlite3"))
    monkeypatch.setattr(app_module,"MAX_UPLOAD",1024*1024)
    monkeypatch.setenv("GEMINI_KEY","test-key")
    monkeypatch.setenv("CDCI_API_KEY","")
    monkeypatch.setenv("CDCI_AUTH_REQUIRED","false")
    monkeypatch.setenv("CDCI_ENV","test")
    monkeypatch.setenv("CDCI_AUTH_MODE","local")
    monkeypatch.setenv("CDCI_RUNTIME_DIR",str(tmp_path))
    # Keep telemetry tests local even when a developer's .env enables Atlas.
    monkeypatch.setenv("MONGODB_URI","")

def png_bytes():
    from PIL import Image
    import io as _io
    buffer=_io.BytesIO();Image.new("RGB",(4,4),"white").save(buffer,format="PNG")
    return buffer.getvalue()

def make_workbook():
    import tempfile
    from pathlib import Path as P
    p=P(tempfile.gettempdir())/"cdci_test_book.xlsx"
    wb=Workbook();wb.active.title="Sheet1";wb.save(p);return p

def test_health_is_available():
    client=TestClient(app_module.app)
    assert client.get("/api/health").status_code==200

def test_upload_queues_durable_job_and_idempotency(monkeypatch,tmp_path):
    setup_api(tmp_path,monkeypatch)
    # Avoid requiring the checked-in sample workbooks in this isolated fixture.
    register=make_workbook()
    monkeypatch.setattr(app_module,"ROOT",tmp_path)
    import shutil
    shutil.copy(register,tmp_path/"ANNEXURE-4_4224-MGDV-6-50-2004-001-C.xlsx")
    shutil.copy(register,tmp_path/"ANNEXURE-2_CDC-SYMBOLS_USED_AND_NOT_USED.xlsx")
    client=TestClient(app_module.app)
    response=client.post("/api/jobs",files={"drawing":("p&id.png",io.BytesIO(png_bytes()),"image/png")},
        headers={"Idempotency-Key":"recruiter-upload-1"})
    assert response.status_code==202,response.text
    job_id=response.json()["job_id"];job=app_module.STORE.get(job_id)
    assert job["status"]=="queued" and job["owner_id"]=="local-demo"
    assert (Path(job["workspace"])/"worker_payload.json").is_file()
    duplicate=client.post("/api/jobs",files={"drawing":("other.png",io.BytesIO(png_bytes()),"image/png")},
        headers={"Idempotency-Key":"recruiter-upload-1"})
    assert duplicate.status_code in (200,202) and duplicate.json()["job_id"]==job_id

def test_upload_rejects_spoofed_png(monkeypatch,tmp_path):
    setup_api(tmp_path,monkeypatch)
    client=TestClient(app_module.app)
    r=client.post("/api/jobs",files={"drawing":("fake.png",io.BytesIO(b"not a png"),"image/png")})
    assert r.status_code==415

def test_upload_rejects_disallowed_and_oversized_files(monkeypatch,tmp_path):
    setup_api(tmp_path,monkeypatch);client=TestClient(app_module.app)
    bad=client.post("/api/jobs",files={"drawing":("bad.exe",io.BytesIO(b"MZ"),"application/octet-stream")})
    assert bad.status_code==415
    huge=client.post("/api/jobs",files={"drawing":("big.png",io.BytesIO(b"x"*(1024*1024+1)),"image/png")})
    assert huge.status_code==413

def test_artifact_download_allowlist(monkeypatch,tmp_path):
    setup_api(tmp_path,monkeypatch);client=TestClient(app_module.app)
    assert client.get("/api/jobs/none/files/../../jobs.sqlite3").status_code==404

def test_cloud_editor_approval_resumes_the_same_job(monkeypatch,tmp_path):
    """A real editor save writes Step 2C artifacts then puts the job back on the queue."""
    setup_api(tmp_path,monkeypatch);client=TestClient(app_module.app)
    workspace=tmp_path/"cloud-review";workspace.mkdir()
    image=workspace/"drawing.png";image.write_bytes(png_bytes())
    (workspace/"worker_payload.json").write_text(__import__("json").dumps({"drawing_path":str(image)}))
    (workspace/"outer_clouds_v2.json").write_text(__import__("json").dumps({
        "clouds":[{"id":"C1","tag":"outer","source":"gemini","confidence":0.9,
                   "scallopedness":1.2,"bbox":[1,1,3,3],"area":4,"polygon":[[1,1],[3,1],[3,3],[1,3]]}],
        "stats":{"image_size":[4,4]}
    }))
    app_module.STORE.create("cloud-review",workspace,"drawing.png")
    app_module.STORE.update("cloud-review",status="awaiting_cloud_review",workflow_phase="awaiting_cloud_review")

    editor=client.get("/api/jobs/cloud-review/cloud-review")
    assert editor.status_code==200
    assert "/api/jobs/cloud-review/cloud-review/data" in editor.text
    approved=client.post("/api/jobs/cloud-review/cloud-review",json={"clouds":[{
        "id":"C1","source":"gemini","status":"approved","confidence":0.9,
        "polygon_display":[[600,600],[1800,600],[1800,1800],[600,1800]],
        "polygon_img":[[1,1],[3,1],[3,3],[1,3]],"polygon_json":[[1,1],[3,1],[3,3],[1,3]]
    }],"edit_summary":{"original_count":1,"deleted":0,"added":0,"modified":0,"merged":0}})
    assert approved.status_code==200,approved.text
    assert (workspace/"approved_clouds.json").is_file()
    assert (workspace/"overlay_approved.jpg").is_file()
    job=app_module.STORE.get("cloud-review")
    assert job["status"]=="queued"
    assert job["payload"]["workflow_phase"]=="post_cloud_review"

def test_completed_job_serves_nested_final_visual(monkeypatch,tmp_path):
    setup_api(tmp_path,monkeypatch);client=TestClient(app_module.app)
    workspace=tmp_path/"visual-job";(workspace/"stages").mkdir(parents=True)
    (workspace/"stages"/"dup_filtered_overview.jpg").write_bytes(b"final-visual")
    app_module.STORE.create("visual-job",workspace,"drawing.png")
    app_module.STORE.update("visual-job",status="completed")
    response=client.get("/api/jobs/visual-job/files/stages/dup_filtered_overview.jpg")
    assert response.status_code==200
    assert response.content==b"final-visual"

def test_stage_insights_expose_completed_stage_output(monkeypatch,tmp_path):
    """The UI can explain a completed stage without another model call."""
    setup_api(tmp_path,monkeypatch);client=TestClient(app_module.app)
    workspace=tmp_path/"insight-job";workspace.mkdir()
    (workspace/"drawing_context.json").write_text(__import__("json").dumps({
        "document_type":"P&ID","width_px":9934,"height_px":7017,"resolution_dpi":300,
        "gemini_classification":{"image_quality":"medium","confidence":0.9}
    }))
    app_module.STORE.create("insight-job",workspace,"drawing.png")
    response=client.get("/api/jobs/insight-job/stage-insights")
    assert response.status_code==200,response.text
    stage=response.json()["stages"][0]
    assert stage["stage"]=="1_format_detection"
    assert "P&ID" in stage["summary"]
    assert stage["details"]["Resolution"]=="9934 × 7017 px"

def test_job_owner_cannot_read_another_principals_job(monkeypatch,tmp_path):
    setup_api(tmp_path,monkeypatch)
    ws=tmp_path/"owned";ws.mkdir()
    app_module.STORE.create("owned",ws,"drawing.png",owner_id="tenant-a")
    from api import app as unused
    from api.security import require_api_key
    from fastapi import Header
    def principal(x_api_key:str|None=Header(default=None)):
        if x_api_key=="tenant-b":return "tenant-b"
        return "tenant-a"
    app_module.app.dependency_overrides[require_api_key]=principal
    try:
        response=TestClient(app_module.app).get("/api/jobs/owned",headers={"X-API-Key":"tenant-b"})
        assert response.status_code==404
    finally:app_module.app.dependency_overrides.clear()

def test_sse_replays_durable_events(monkeypatch,tmp_path):
    setup_api(tmp_path,monkeypatch);ws=tmp_path/"job-sse";ws.mkdir()
    app_module.STORE.create("sse-job",ws,"drawing.png")
    app_module.STORE.event("sse-job","test.event",step="test")
    app_module.STORE.update("sse-job",status="completed")
    r=TestClient(app_module.app).get("/api/jobs/sse-job/events",headers={"Last-Event-ID":"0"})
    assert r.status_code==200 and "test.event" in r.text

def test_batch_upload_enqueues_independent_jobs(monkeypatch,tmp_path):
    setup_api(tmp_path,monkeypatch)
    register=make_workbook()
    monkeypatch.setattr(app_module,"ROOT",tmp_path)
    import shutil
    shutil.copy(register,tmp_path/"ANNEXURE-4_4224-MGDV-6-50-2004-001-C.xlsx")
    shutil.copy(register,tmp_path/"ANNEXURE-2_CDC-SYMBOLS_USED_AND_NOT_USED.xlsx")
    client=TestClient(app_module.app)
    response=client.post("/api/jobs/batch",files=[
      ("drawings",("one.png",io.BytesIO(png_bytes()),"image/png")),
      ("drawings",("two.png",io.BytesIO(png_bytes()),"image/png"))
    ])
    assert response.status_code==202,response.text
    payload=response.json()
    assert payload["count"]==2 and len({item["job_id"] for item in payload["jobs"]})==2
    assert all(app_module.STORE.get(item["job_id"])["status"]=="queued" for item in payload["jobs"])

def test_batch_rewinds_shared_register_and_sow_uploads(monkeypatch,tmp_path):
    setup_api(tmp_path,monkeypatch)
    monkeypatch.setattr(app_module,"ROOT",tmp_path)
    client=TestClient(app_module.app)
    import io as _io
    register=make_workbook().read_bytes()
    sow=make_workbook().read_bytes()
    response=client.post("/api/jobs/batch",files=[
      ("drawings",("one.png",io.BytesIO(png_bytes()),"image/png")),
      ("drawings",("two.png",io.BytesIO(png_bytes()),"image/png")),
      ("register",("register.xlsx",_io.BytesIO(register),"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
      ("sow",("sow.xlsx",_io.BytesIO(sow),"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))
    ])
    assert response.status_code==202,response.text
    for item in response.json()["jobs"]:
        job=app_module.STORE.get(item["job_id"])
        payload=Path(job["workspace"])/"worker_payload.json"
        body=__import__("json").loads(payload.read_text(encoding="utf-8"))
        assert Path(body["register_path"]).stat().st_size>0
        assert Path(body["sow_path"]).stat().st_size>0


def test_usage_endpoints(monkeypatch,tmp_path):
    setup_api(tmp_path,monkeypatch)
    from api.telemetry import record_gemini_usage
    from types import SimpleNamespace
    record_gemini_usage(job_id="job-u1",stage="step1",model="gemini-2.5-flash",
                        usage=SimpleNamespace(prompt_token_count=100,candidates_token_count=50,total_token_count=150))
    app_module.STORE.create("job-u1",tmp_path/"u1","test.png",owner_id="local-demo")
    client=TestClient(app_module.app)
    res=client.get("/api/jobs/job-u1/usage")
    assert res.status_code==200
    assert res.json()["input_tokens"]==100
    assert res.json()["output_tokens"]==50
    all_res=client.get("/api/usage")
    assert all_res.status_code==200
    assert all_res.json()["total_tokens"]>=150
