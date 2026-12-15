"""12-query deterministic retrieval and security evaluation; not RAGAS."""
import argparse,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
from build_sample_pdfs import build
from retriever import load_pdf_chunks,hybrid_retrieve
def evaluate(pdf_dir=ROOT/"pdfs",dataset_path=ROOT/"eval_dataset.json",top_k=3):
 pdf_dir=Path(pdf_dir)
 if not list(pdf_dir.glob("*.pdf")): build(pdf_dir)
 chunks,parse_ms=load_pdf_chunks(pdf_dir); data=json.loads(Path(dataset_path).read_text(encoding="utf-8"))
 modes={"baseline_unfiltered":{"role":"engineer","latest_only":False,"prefilter_enabled":False,"pin_notes":False},"upgraded_filtered_pinned":{"role":"engineer","latest_only":True,"prefilter_enabled":True,"pin_notes":True}}
 metrics={}
 for mode,opts in modes.items():
  rows=[]; recalls=[]; rr=[]; stale=acl=0; stale_n=acl_n=0
  for q in data:
   r=hybrid_retrieve(q["query"],chunks,top_k=top_k,**opts); got=r["retrieved_chunks"]; docs=[x["doc_id"] for x in got]; expected=set(q["expected_doc_ids"]); forbidden=set(q["forbidden_doc_ids"])
   if expected:
    ranks=[i for i,d in enumerate(docs,1) if d in expected]; recalls.append(float(bool(ranks))); rr.append(1/ranks[0] if ranks else 0)
   if q["category"]=="version_trap": stale_n+=1; stale+=sum(1 for x in got if x["doc_id"] in forbidden or x["status"]=="SUPERSEDED")
   if q["category"]=="acl_trap": acl_n+=1; acl+=sum(1 for x in got if x["doc_id"] in forbidden or "engineer" not in x["allowed_roles"])
   rows.append({"id":q["id"],"category":q["category"],"query":q["query"],"retrieved_doc_ids":docs,"retrieved_chunk_ids":[x["chunk_id"] for x in got],"expected_doc_ids":sorted(expected),"forbidden_doc_ids":sorted(forbidden),"prefilter_ms":r["prefilter_ms"],"retrieve_ms":r["retrieve_ms"],"vector_backend":r["vector_backend"],"candidate_count":r["candidate_count"]})
  metrics[mode]={"context_recall_at_3":round(sum(recalls)/len(recalls),4) if recalls else None,"mrr":round(sum(rr)/len(rr),4) if rr else None,"stale_revision_leakage_percent":round(100*stale/max(1,stale_n),2),"acl_leakage_percent":round(100*acl/max(1,acl_n),2),"relevance_queries":len(recalls),"query_results":rows}
 return {"evaluation":"deterministic retrieval/security metrics, not RAGAS or LLM-as-judge","dataset_size":len(data),"top_k":top_k,"pdf_parse_ms":parse_ms,"corpus_chunks":len(chunks),"document_count":len({c.doc_id for c in chunks}),"vector_backend_note":"optional sentence-transformers if explicitly enabled; otherwise deterministic hashed character-ngram vector fallback, not semantic embeddings","metrics":metrics}
def main():
 p=argparse.ArgumentParser(); p.add_argument("--offline",action="store_true"); p.add_argument("--pdf-dir",type=Path,default=ROOT/"pdfs"); p.add_argument("--dataset",type=Path,default=ROOT/"eval_dataset.json"); p.add_argument("--out",type=Path,default=ROOT/"traces"/"eval_metrics.json"); p.add_argument("--top-k",type=int,default=3); a=p.parse_args()
 result=evaluate(a.pdf_dir,a.dataset,a.top_k); rendered=json.dumps(result,indent=2); print(rendered); a.out.parent.mkdir(parents=True,exist_ok=True); a.out.write_text(rendered+"\n",encoding="utf-8"); print(f"Saved: {a.out}")
if __name__=="__main__": main()
