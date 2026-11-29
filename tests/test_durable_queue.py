import json
import sqlite3
from datetime import datetime, timedelta, timezone
import pytest
from api.store import JobStore, LeaseLost

def test_legacy_jobs_database_is_migrated_before_claim(tmp_path):
    database=tmp_path/"jobs.sqlite3"
    with sqlite3.connect(database) as db:
        db.execute("""CREATE TABLE jobs(
            job_id TEXT PRIMARY KEY,status TEXT NOT NULL,workspace TEXT NOT NULL,
            input_name TEXT NOT NULL,created_at TEXT NOT NULL,updated_at TEXT NOT NULL,
            payload TEXT NOT NULL)""")
    store=JobStore(database)
    ws=tmp_path/"legacy";ws.mkdir()
    store.create("legacy-job",ws,"drawing.png")
    item=store.claim_next("worker",90)
    assert item and item["job_id"]=="legacy-job" and item["attempts"]==1

def test_worker_can_start_and_finish_a_queued_job(tmp_path,monkeypatch):
    from api.worker import run_once,WORKER_ID
    monkeypatch.setenv("CDCI_WORKER_LEASE_SECONDS","90")
    workspace=tmp_path/"worker-job";workspace.mkdir()
    (workspace/"worker_payload.json").write_text(json.dumps({"job_id":"worker-job","workspace":str(workspace)}))
    store=JobStore(tmp_path/"jobs.sqlite3")
    store.create("worker-job",workspace,"drawing.png")
    class Graph:
        def invoke(self,state,config):
            return {"pair_evals":[],"extraction_scope":"FULL_DRAWING"}
    assert run_once(store,Graph()) is True
    job=store.get("worker-job")
    assert job["status"]=="completed"
    assert any(e["event"]=="job.started" for e in job["events"])

def test_worker_pauses_after_cloud_detection_until_editor_approval(tmp_path,monkeypatch):
    """The first worker pass must release its lease for the real Step 2C review."""
    from api.worker import run_once
    monkeypatch.setenv("CDCI_WORKER_LEASE_SECONDS","90")
    workspace=tmp_path/"cloud-review-job";workspace.mkdir()
    (workspace/"worker_payload.json").write_text(json.dumps({
        "job_id":"cloud-review-job","workspace":str(workspace),"workflow_phase":"initial"
    }))
    store=JobStore(tmp_path/"jobs.sqlite3")
    store.create("cloud-review-job",workspace,"drawing.png")
    class ReviewGraph:
        def invoke(self,state,config): return {"pair_evals":[{"eval_id":"eval_01_format_title","status":"PASS"}]}
    class ResumeGraph:
        def invoke(self,state,config): raise AssertionError("resume graph must not run before approval")

    assert run_once(store,ResumeGraph(),review_graph=ReviewGraph()) is True

    job=store.get("cloud-review-job")
    assert job["status"]=="awaiting_cloud_review"
    assert job["payload"]["workflow_phase"]=="awaiting_cloud_review"
    assert any(e["event"]=="cloud_review.requested" for e in job["events"])

def test_claim_queued_job_is_atomic_and_leased(tmp_path):
    store=JobStore(tmp_path/"jobs.sqlite3"); ws=tmp_path/"job"; ws.mkdir()
    store.create("job-1",ws,"drawing.pdf")
    item=store.claim_next("worker-a",90)
    assert item and item["job_id"]=="job-1" and item["attempts"]==1
    assert item["lease_token"]==1
    assert store.claim_next("worker-b",90) is None
    assert store.heartbeat("job-1","worker-a",90,item["lease_token"])

def test_job_events_are_replayable_by_id(tmp_path):
    store=JobStore(tmp_path/"jobs.sqlite3"); ws=tmp_path/"job"; ws.mkdir()
    store.create("job-2",ws,"drawing.png"); store.event("job-2","stage.started",step="extract")
    first=store.events_after("job-2",0); last=first[-1]["event_id"]
    store.event("job-2","stage.completed",step="extract")
    later=store.events_after("job-2",last)
    assert len(later)==1 and later[0]["event"]=="stage.completed"

def test_idempotency_key_returns_existing_job(tmp_path):
    store=JobStore(tmp_path/"jobs.sqlite3")
    one=store.create("job-1",tmp_path/"one","one.pdf","request-123")
    two=store.create("job-2",tmp_path/"two","two.pdf","request-123")
    assert one[1] is True and two[1] is False and two[0]["job_id"]=="job-1"

def test_stale_worker_is_fenced_after_reclaim(tmp_path):
    store=JobStore(tmp_path/"jobs.sqlite3"); ws=tmp_path/"job"; ws.mkdir()
    store.create("fenced",ws,"d.pdf")
    old=store.claim_next("worker-old",1)
    assert old
    with store._connect() as db:
        expired=(datetime.now(timezone.utc)-timedelta(seconds=5)).isoformat()
        db.execute("UPDATE jobs SET lease_until=? WHERE job_id='fenced'",(expired,))
    new=store.claim_next("worker-new",90)
    assert new and new["lease_token"]==old["lease_token"]+1
    with pytest.raises(LeaseLost):
        store.finish("fenced","worker-old","completed",lease_token=old["lease_token"])
    assert store.owns_lease("fenced","worker-new",new["lease_token"])
    assert not store.event_if_owned("fenced","worker-old",old["lease_token"],"job.completed")
    store.finish("fenced","worker-new","completed",lease_token=new["lease_token"])
    assert store.get("fenced")["status"]=="completed"

def test_queue_metrics_stats_include_wait_and_running_lease(tmp_path):
    store=JobStore(tmp_path/"jobs.sqlite3"); ws=tmp_path/"job"; ws.mkdir()
    store.create("metrics",ws,"d.pdf")
    item=store.claim_next("worker-a",90)
    stats=store.queue_stats()
    assert stats["queued"]==0 and stats["running"]==1 and stats["expired_leases"]==0
    assert stats["worker_heartbeat_age_seconds_max"]>=0

def test_human_review_records_actual_queue_id(tmp_path):
    store=JobStore(tmp_path/"jobs.sqlite3"); ws=tmp_path/"job"; ws.mkdir()
    (ws/"human_review_queue.json").write_text(json.dumps({"items":[
      {"queue_id":"CANON-42","candidate_id":"cand-1","tag_text":"PIT-42"}]}),encoding="utf-8")
    store.create("job-3",ws,"drawing.pdf")
    result=store.decide_review("job-3","CANON-42","approve","qa-user","checked")
    assert result["human_decision"]=="approve"
    assert json.loads((ws/"human_review_queue.json").read_text())["items"][0]["human_reviewer"]=="qa-user"

def test_expired_owner_cannot_emit_fenced_event_or_finish(tmp_path):
    store=JobStore(tmp_path/"jobs.sqlite3"); ws=tmp_path/"job"; ws.mkdir()
    store.create("expiry",ws,"p.pdf")
    item=store.claim_next("worker",1)
    with store._connect() as db:
        expired=(datetime.now(timezone.utc)-timedelta(seconds=3)).isoformat()
        db.execute("UPDATE jobs SET lease_until=? WHERE job_id='expiry'",(expired,))
    assert not store.event_if_owned("expiry","worker",item["lease_token"],"job.completed")
    with pytest.raises(LeaseLost):
        store.finish("expiry","worker","completed",lease_token=item["lease_token"])

def test_terminal_event_is_committed_atomically_with_finish(tmp_path):
    store=JobStore(tmp_path/"jobs.sqlite3");ws=tmp_path/"job";ws.mkdir()
    store.create("terminal",ws,"drawing.pdf")
    item=store.claim_next("worker-1",90)
    store.finish("terminal","worker-1","completed",lease_token=item["lease_token"],
        message="done",_terminal_event="job.completed",_terminal_fields={"artifact_count":2})
    job=store.get("terminal")
    assert job["status"]=="completed"
    terminal=[event for event in job["events"] if event["event"]=="job.completed"]
    assert len(terminal)==1 and terminal[0]["artifact_count"]==2
    assert store.claim_next("worker-2",90) is None
