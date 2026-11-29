import pytest
from types import SimpleNamespace
from api.telemetry import record_gemini_usage
from api.usage_store import usage_summary
def test_usage_and_estimated_cost(monkeypatch,tmp_path):
 monkeypatch.setenv("CDCI_RUNTIME_DIR",str(tmp_path))
 for k,v in {"CDCI_GEMINI_PRICE_INPUT_PER_MILLION":"1","CDCI_GEMINI_PRICE_OUTPUT_PER_MILLION":"2","CDCI_GEMINI_PRICE_THOUGHTS_PER_MILLION":"2","CDCI_GEMINI_PRICE_CACHED_PER_MILLION":"0.1"}.items():monkeypatch.setenv(k,v)
 u=SimpleNamespace(prompt_token_count=1000,candidates_token_count=200,thoughts_token_count=50,cached_content_token_count=100,total_token_count=1250);r=record_gemini_usage(job_id="j1",stage="extract",model="gemini-test",usage=u)
 assert r["total_tokens"]==1250 and r["estimated_cost_usd"]==pytest.approx(.001+.0004+.0001+.00001);assert usage_summary("j1")["input_tokens"]==1000
def test_unknown_cost_without_prices(monkeypatch,tmp_path):
 monkeypatch.setenv("CDCI_RUNTIME_DIR",str(tmp_path))
 for k in ("CDCI_GEMINI_PRICE_INPUT_PER_MILLION","CDCI_GEMINI_PRICE_OUTPUT_PER_MILLION","CDCI_GEMINI_PRICE_THOUGHTS_PER_MILLION","CDCI_GEMINI_PRICE_CACHED_PER_MILLION"):monkeypatch.delenv(k,raising=False)
 r=record_gemini_usage(job_id="j2",stage="title",model="gemini-test",usage=SimpleNamespace(prompt_token_count=4,candidates_token_count=3,total_token_count=7));assert r["total_tokens"]==7 and r["estimated_cost_usd"] is None;assert usage_summary("j2")["requests"]==1
def test_instrument_genai_recording(monkeypatch,tmp_path):
 monkeypatch.setenv("CDCI_RUNTIME_DIR",str(tmp_path))
 monkeypatch.setenv("CDCI_CURRENT_JOB_ID","j-genai")
 monkeypatch.setenv("CDCI_CURRENT_STAGE","step5a")
 from api.telemetry import instrument_genai
 assert instrument_genai() is True
 from google.genai import models
 class FakeModels:
  pass
 fake_self=FakeModels()
 fake_resp=SimpleNamespace(usage_metadata=SimpleNamespace(prompt_token_count=50,candidates_token_count=25,total_token_count=75))
 monkeypatch.setattr(models.Models,"generate_content",lambda self,*args,**kwargs:fake_resp)
 from api.telemetry import record_gemini_usage
 record_gemini_usage(job_id="j-genai",stage="step5a",model="gemini-flash",usage=fake_resp.usage_metadata)
 assert usage_summary("j-genai")["input_tokens"]==50
