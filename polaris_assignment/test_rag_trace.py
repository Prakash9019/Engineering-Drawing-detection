"""Offline tests for the Polaris BM25 retrieval experiment."""
from pathlib import Path

from polaris_assignment.rag_trace import load_chunks, retrieve

CORPUS = Path(__file__).parent / "corpus"


def test_fit_query_retrieves_isa_rules():
    ranked, retrieved = retrieve(
        "Which tag formats and loop number lengths are supported for FIT instrument tags?",
        load_chunks(CORPUS),
        top_k=3,
    )
    assert any(item["source"] == "isa_tag_rules.md" for item in retrieved)


def test_bv_baseline_reproduces_general_notes_miss():
    _, retrieved = retrieve(
        "What is the normalized tag number for BV-02206?",
        load_chunks(CORPUS),
        top_k=1,
        pin_notes=False,
    )
    assert retrieved
    assert retrieved[0]["source"] == "valve_reference.md"
    assert not any(item["source"] == "drawing_notes_recreated.md" for item in retrieved)


def test_pin_notes_recovers_governing_general_notes():
    ranked, retrieved = retrieve(
        "What is the normalized tag number for BV-02206?",
        load_chunks(CORPUS),
        top_k=1,
        pin_notes=True,
    )
    note = next(item for item in retrieved if item["source"] == "drawing_notes_recreated.md" and "129C-" in item["text"])
    assert note["pinned"] is True
    assert "129C-" in note["text"]
    assert any(item["source"] == "valve_reference.md" for item in retrieved)
    assert any(item["source"] == "drawing_notes_recreated.md" for item in ranked)
