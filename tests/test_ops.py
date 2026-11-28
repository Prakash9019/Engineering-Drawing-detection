from api.metrics import render_metrics
from api.security import require_api_key
from api.store import JobStore
from fastapi import HTTPException
import pytest

def test_metrics_include_queue_observability(tmp_path):
    text=render_metrics([{"status":"completed","workspace":str(tmp_path)}],
      {"queued":2,"running":1,"expired_leases":1,"oldest_queued_seconds":12.5,
       "queue_wait_seconds_sum":15,"worker_heartbeat_age_seconds_max":3})
    assert 'cdci_jobs_total{status="completed"} 1' in text
    assert "cdci_queue_depth 2.000" in text
    assert "cdci_queue_oldest_age_seconds 12.500" in text
    assert "cdci_expired_worker_leases 1.000" in text

def test_auth_rejects_wrong_key(monkeypatch):
    monkeypatch.setenv("CDCI_ENV","development");monkeypatch.setenv("CDCI_AUTH_MODE","local")
    monkeypatch.setenv("CDCI_API_KEY","secret")
    with pytest.raises(HTTPException) as exc:require_api_key("wrong")
    assert exc.value.status_code==401

def test_auth_accepts_correct_key(monkeypatch):
    monkeypatch.setenv("CDCI_ENV","development");monkeypatch.setenv("CDCI_AUTH_MODE","local")
    monkeypatch.setenv("CDCI_API_KEY","secret")
    assert require_api_key("secret")=="local-demo"

def test_shared_key_auth_fails_outside_local(monkeypatch):
    monkeypatch.setenv("CDCI_ENV","production");monkeypatch.setenv("CDCI_AUTH_MODE","local")
    monkeypatch.setenv("CDCI_API_KEY","secret")
    with pytest.raises(HTTPException) as exc:require_api_key("secret")
    assert exc.value.status_code==503

def test_oidc_mode_fails_closed_until_adapter_exists(monkeypatch):
    monkeypatch.setenv("CDCI_ENV","production");monkeypatch.setenv("CDCI_AUTH_MODE","oidc")
    with pytest.raises(HTTPException) as exc:require_api_key("anything")
    assert exc.value.status_code==503
