"""12-query deterministic retrieval/security evaluation with optional OpenRouter answer probes."""
import argparse,json,sys,os,re
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
from build_sample_pdfs import build
from retriever import load_pdf_chunks,hybrid_retrieve
def evaluate(pdf_dir=ROOT/"pdfs",dataset_path=ROOT/"eval_dataset.json",top_k=3,with_llm=False,model=None):
 pdf_dir=Path(pdf_dir)
 if not list(pdf_dir.glob("*.pdf")): build(pdf_dir)
 chunks,parse_ms=load_pdf_chunks(pdf_dir); data=json.loads(Path(dataset_path).read_text(encoding="utf-8"))
 modes={"baseline_unfiltered":{"role":"engineer","latest_only":False,"prefilter_enabled":False,"pin_notes":False},"upgraded_filtered_pinned":{"role":"engineer","latest_only":True,"prefilter_enabled":True,"pin_notes":True}}
 metrics={}
 for mode,opts in modes.items():
  rows=[]; recalls=[]; reciprocal=[]; precisions=[]; stale_queries=acl_queries=0; stale_leak_queries=acl_leak_queries=0
  for q in data:
   r=hybrid_retrieve(q["query"],chunks,top_k=top_k,**opts); got=r["retrieved_chunks"]; docs=[x["doc_id"] for x in got]; expected=set(q["expected_doc_ids"]); forbidden=set(q["forbidden_doc_ids"])
   if expected:
    ranks=[i for i,d in enumerate(docs,1) if d in expected]; recalls.append(float(bool(ranks))); reciprocal.append(1/ranks[0] if ranks else 0)
    precisions.append(sum(1 for x in got if x["doc_id"] in expected)/max(1,len(got)))
   stale_hit=any(x["doc_id"] in forbidden or x["status"]=="SUPERSEDED" for x in got)
   acl_hit=any(x["doc_id"] in forbidden or "engineer" not in x["allowed_roles"] for x in got)
   if q["category"]=="version_trap": stale_queries+=1; stale_leak_queries+=int(stale_hit)
   if q["category"]=="acl_trap": acl_queries+=1; acl_leak_queries+=int(acl_hit)
   row={"id":q["id"],"category":q["category"],"query":q["query"],"retrieved_doc_ids":docs,"retrieved_chunk_ids":[x["chunk_id"] for x in got],"expected_doc_ids":sorted(expected),"forbidden_doc_ids":sorted(forbidden),"prefilter_ms":r["prefilter_ms"],"retrieve_ms":r["retrieve_ms"],"vector_backend":r["vector_backend"],"candidate_count":r["candidate_count"]}
   if with_llm and mode=="upgraded_filtered_pinned":
    from rag_trace import generate_answer
    model=model or os.getenv("OPENROUTER_MODEL","meta/muse-ember-1.1:free")
    generated=generate_answer(q["query"],got,model); answer=generated["text"]
    ev_tokens=set(re.findall(r"[a-z0-9-]+", " ".join(x["text"] for x in got).lower()))
    ans_tokens=[x for x in re.findall(r"[a-z0-9-]+",answer.lower()) if len(x)>2]
    row["llm_answer"]=answer; row["llm_model"]=generated.get("returned_model") or generated.get("requested_model")
    row["faithfulness_lexical_proxy"]=round(sum(1 for x in ans_tokens if x in ev_tokens)/max(1,len(ans_tokens)),4)
    terms=[x.lower() for x in q["expected_terms"]]
    row["expected_term_coverage"]=round(sum(1 for x in terms if x in answer.lower())/max(1,len(terms)),4) if terms else None
    row["llm_usage"]=generated.get("usage",{})
   rows.append(row)
  metrics[mode]={"context_recall_at_3":round(sum(recalls)/len(recalls),4) if recalls else None,"mrr":round(sum(reciprocal)/len(reciprocal),4) if reciprocal else None,"context_precision_at_3":round(sum(precisions)/len(precisions),4) if precisions else None,"stale_revision_leakage_percent":round(100*stale_leak_queries/max(1,stale_queries),2),"acl_leakage_percent":round(100*acl_leak_queries/max(1,acl_queries),2),"relevance_queries":len(recalls),"query_results":rows}
 return {"evaluation":"deterministic retrieval/security metrics; lexical faithfulness proxy is not formal RAGAS","dataset_size":len(data),"top_k":top_k,"pdf_parse_ms":parse_ms,"corpus_chunks":len(chunks),"document_count":len({c.doc_id for c in chunks}),"with_llm":with_llm,"vector_backend_note":"optional sentence-transformers if explicitly enabled; otherwise deterministic hashed character-ngram vector fallback, not semantic embeddings","metrics":metrics}
def main():
 p=argparse.ArgumentParser(); p.add_argument("--offline",action="store_true",help="No LLM calls; default deterministic mode"); p.add_argument("--with-llm",action="store_true",help="Generate upgraded-path answers via OpenRouter (requires OPENROUTER_API_KEY)"); p.add_argument("--model",default=os.getenv("OPENROUTER_MODEL","meta/muse-ember-1.1:free")); p.add_argument("--pdf-dir",type=Path,default=ROOT/"pdfs"); p.add_argument("--dataset",type=Path,default=ROOT/"eval_dataset.json"); p.add_argument("--out",type=Path,default=ROOT/"traces"/"eval_metrics.json"); p.add_argument("--top-k",type=int,default=3); a=p.parse_args()
 result=evaluate(a.pdf_dir,a.dataset,a.top_k,a.with_llm,a.model); rendered=json.dumps(result,indent=2); print(rendered); a.out.parent.mkdir(parents=True,exist_ok=True); a.out.write_text(rendered+"\n",encoding="utf-8"); print(f"Saved: {a.out}")
if __name__=="__main__": main()
