"""Optional Langfuse and OpenTelemetry tracing plus Gemini usage capture."""
from __future__ import annotations
import logging,os,time
from contextlib import contextmanager
from typing import Any,Iterator
log=logging.getLogger("cdci.telemetry");_langfuse=None;_tracer=None;_configured=False;_genai_instrumented=False
def instrument_genai()->bool:
 global _genai_instrumented
 if _genai_instrumented:return True
 try:
  from google.genai import models as gm
  _orig=gm.Models.generate_content
  def _wrapped(self,*args,**kwargs):
   t0=time.perf_counter();model=kwargs.get("model") or (args[0] if args else "gemini")
   resp=_orig(self,*args,**kwargs)
   dur=round(time.perf_counter()-t0,4)
   if hasattr(resp,"usage_metadata") and resp.usage_metadata:
    try:
     jid=os.getenv("CDCI_CURRENT_JOB_ID","unassigned");stg=os.getenv("CDCI_CURRENT_STAGE","gemini")
     record_gemini_usage(job_id=jid,stage=stg,model=str(model),usage=resp.usage_metadata,elapsed_seconds=dur)
    except Exception:pass
   return resp
  gm.Models.generate_content=_wrapped;_genai_instrumented=True;return True
 except Exception as exc:log.debug("google.genai instrumentation skipped: %s",exc);return False
def configure_telemetry(service_name:str="cdci-drawing-intelligence"):
 global _langfuse,_tracer,_configured
 if _configured:return
 _configured=True
 if os.getenv("CDCI_TELEMETRY_ENABLED","true").lower() not in {"1","true","yes","on"}:return
 try:
  from opentelemetry import trace
  from opentelemetry.sdk.resources import Resource
  from opentelemetry.sdk.trace import TracerProvider
  from opentelemetry.sdk.trace.export import BatchSpanProcessor
  from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
  endpoint=os.getenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")
  if endpoint:
   provider=TracerProvider(resource=Resource.create({"service.name":service_name}));provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)));trace.set_tracer_provider(provider)
  _tracer=trace.get_tracer(service_name)
 except ImportError as exc:log.debug("OTel packages not installed: %s",exc)
 except Exception as exc:log.warning("OTel setup unavailable: %s",exc)
 if os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"):
  try:
   from langfuse import get_client
   _langfuse=get_client()
  except ImportError as exc:log.debug("Langfuse package not installed: %s",exc)
  except Exception as exc:log.warning("Langfuse setup unavailable: %s",exc)
 instrument_genai()
@contextmanager
def observation(name:str,*,job_id:str|None=None,stage:str|None=None,metadata:dict[str,Any]|None=None)->Iterator[dict[str,Any]]:
 configure_telemetry();attrs={"job_id":job_id or "","stage":stage or ""}
 if metadata:attrs.update({str(k):v for k,v in metadata.items() if isinstance(v,(str,int,float,bool))})
 started=time.perf_counter();state={"error":None};oc=lc=None;ospan=lspan=None
 try:
  if _tracer:
   oc=_tracer.start_as_current_span(name,attributes={f"cdci.{k}":v for k,v in attrs.items()});ospan=oc.__enter__()
  if _langfuse:
   lc=_langfuse.start_as_current_observation(as_type="span",name=name,metadata=attrs);lspan=lc.__enter__()
  yield state
 except Exception as exc:
  state["error"]=str(exc)
  if ospan:
   try:ospan.record_exception(exc)
   except Exception:pass
  if lspan:
   try:lspan.update(level="ERROR",status_message=str(exc))
   except Exception:pass
  raise
 finally:
  elapsed=round(time.perf_counter()-started,6)
  if ospan:
   try:ospan.set_attribute("cdci.duration_seconds",elapsed)
   except Exception:pass
  if lspan:
   try:lspan.update(metadata={**attrs,"duration_seconds":elapsed},level="ERROR" if state["error"] else "DEFAULT")
   except Exception:pass
  for cm in (lc,oc):
   if cm:
    try:cm.__exit__(None,None,None)
    except Exception:log.exception("Trace close failed")
def record_gemini_usage(*,job_id:str,stage:str,model:str,usage:Any,elapsed_seconds:float|None=None,request_id:str|None=None)->dict[str,Any]:
 from api.usage_store import record_usage
 def val(*names):
  for n in names:
   v=getattr(usage,n,None) if usage is not None else None
   if v is not None:return int(v)
  return 0
 prompt=val("prompt_token_count","prompt_tokens");output=val("candidates_token_count","response_token_count","output_tokens");thoughts=val("thoughts_token_count");cached=val("cached_content_token_count");total=val("total_token_count") or prompt+output+thoughts
 keys={"input":"CDCI_GEMINI_PRICE_INPUT_PER_MILLION","output":"CDCI_GEMINI_PRICE_OUTPUT_PER_MILLION","thoughts":"CDCI_GEMINI_PRICE_THOUGHTS_PER_MILLION","cached":"CDCI_GEMINI_PRICE_CACHED_PER_MILLION"};rates={k:os.getenv(v) for k,v in keys.items()};cost=None
 try:
  if all(v not in (None,"") for v in rates.values()):cost=(prompt*float(rates["input"])+output*float(rates["output"])+thoughts*float(rates["thoughts"])+cached*float(rates["cached"]))/1_000_000
 except (TypeError,ValueError):pass
 row={"job_id":job_id,"stage":stage,"provider":"google-gemini","model":model,"input_tokens":prompt,"output_tokens":output,"thought_tokens":thoughts,"cached_tokens":cached,"total_tokens":total,"estimated_cost_usd":cost,"pricing_configured":cost is not None,"duration_seconds":elapsed_seconds,"provider_request_id":request_id};record_usage(row)
 if _langfuse:
  try:
   with _langfuse.start_as_current_observation(as_type="generation",name=f"gemini:{stage}",model=model,usage_details={"input":prompt,"output":output,"total":total},metadata={"job_id":job_id,"thought_tokens":thoughts,"cached_tokens":cached,"estimated_cost_usd":cost}):pass
  except Exception:log.exception("Langfuse usage observation failed")
 if _tracer:
  try:
   with _tracer.start_as_current_span("gen_ai.request") as span:
    span.set_attribute("gen_ai.system","google");span.set_attribute("gen_ai.request.model",model);span.set_attribute("gen_ai.usage.input_tokens",prompt);span.set_attribute("gen_ai.usage.output_tokens",output);span.set_attribute("cdci.job_id",job_id);span.set_attribute("cdci.stage",stage)
    if cost is not None:span.set_attribute("cdci.estimated_cost_usd",cost)
  except Exception:pass
 return row
