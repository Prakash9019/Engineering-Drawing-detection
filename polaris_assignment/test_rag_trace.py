"""Offline PDF ingestion, hybrid ranking, ACL/version safety and eval tests."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
from build_sample_pdfs import build
from retriever import load_pdf_chunks,hybrid_retrieve,prefilter
from eval_suite import evaluate
def setup(tmp_path):
 pdf=tmp_path/"pdfs"; build(pdf); chunks,_=load_pdf_chunks(pdf); return pdf,chunks
def test_pdf_page_metadata_and_corpus_size(tmp_path):
 _,chunks=setup(tmp_path)
 assert len(chunks)>=20
 assert {x.doc_id for x in chunks}=={"ISA51-TAG-V2","PID-402-REVA","PID-402-REVB","RESTRICTED-CLIENT-V1"}
 assert any(x.page_number==2 and x.section_type=="governing_rule" and x.doc_id=="PID-402-REVB" for x in chunks)
def test_acl_filter_happens_before_scoring(tmp_path):
 _,chunks=setup(tmp_path); candidates=prefilter(chunks,"engineer",True)
 assert candidates and all("engineer" in x.allowed_roles for x in candidates)
 result=hybrid_retrieve("Client Alpha confidential unit price discount ceiling",chunks)
 assert not any(x["doc_id"]=="RESTRICTED-CLIENT-V1" for x in result["retrieved_chunks"])
def test_superseded_revision_is_filtered(tmp_path):
 _,chunks=setup(tmp_path); r=hybrid_retrieve("current AFC Unit 129C valve area prefix",chunks)
 assert not any(x["status"]=="SUPERSEDED" for x in r["retrieved_chunks"])
 assert any(x["doc_id"]=="PID-402-REVB" for x in r["retrieved_chunks"])
def test_rrf_has_independent_bm25_and_vector_ranks(tmp_path):
 _,chunks=setup(tmp_path); r=hybrid_retrieve("FIT instrument tag loop digits",chunks)
 assert r["all_ranked_scores"] and all({"bm25_rank","vector_rank","rrf_score"}<=set(x) for x in r["all_ranked_scores"])
def test_selective_pin_is_active_drawing_scoped(tmp_path):
 _,chunks=setup(tmp_path); r=hybrid_retrieve("normalized tag for BV-02206",chunks,top_k=1,pin_notes=True)
 pinned=[x for x in r["retrieved_chunks"] if x["pinned"]]
 assert pinned and all(x["doc_id"]=="PID-402-REVB" and x["revision"]=="B" and x["section_type"]=="governing_rule" and x["status"]=="AFC" for x in pinned)
def test_eval_reports_zero_upgraded_leakage(tmp_path):
 pdf=tmp_path/"pdfs"; build(pdf); r=evaluate(pdf,ROOT/"eval_dataset.json")
 b=r["metrics"]["baseline_unfiltered"]; u=r["metrics"]["upgraded_filtered_pinned"]
 assert b["stale_revision_leakage_percent"]>0 and b["acl_leakage_percent"]>0
 assert u["stale_revision_leakage_percent"]==0 and u["acl_leakage_percent"]==0
 assert r["dataset_size"]==12

def test_latest_revision_wins_even_if_both_are_marked_active(tmp_path):
    from dataclasses import replace
    _,chunks=setup(tmp_path)
    revised=[replace(x,status="AFC") if x.doc_id=="PID-402-REVA" else x for x in chunks]
    eligible=prefilter(revised,role="engineer",latest_only=True)
    assert any(x.doc_id=="PID-402-REVB" for x in eligible)
    assert not any(x.doc_id=="PID-402-REVA" for x in eligible)

def test_committed_pdf_fixtures_are_parseable():
    chunks,_=load_pdf_chunks(ROOT/"pdfs")
    assert len(chunks)>=10
    assert any(x.doc_id=="PID-402-REVB" and x.page_number==2 and x.section_type=="governing_rule" for x in chunks)
    assert any(x.doc_id=="RESTRICTED-CLIENT-V1" and "admin" in x.allowed_roles and "engineer" not in x.allowed_roles for x in chunks)
