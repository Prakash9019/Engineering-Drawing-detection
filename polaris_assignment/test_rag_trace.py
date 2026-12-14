"""Offline tests for the Polaris BM25 retrieval experiment."""
from pathlib import Path

from polaris_assignment.rag_trace import load_chunks, retrieve

CORPUS = Path(__file__).parent / "corpus"


def test_fit_query_retrieves_isa_rules():
    _, retrieved = retrieve(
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


def test_pin_notes_recovers_only_the_governing_rule_paragraph():
    _, retrieved = retrieve(
        "What is the normalized tag number for BV-02206?",
        load_chunks(CORPUS),
        top_k=1,
        pin_notes=True,
    )
    pinned = [item for item in retrieved if item["pinned"]]
    assert len(pinned) == 1
    assert pinned[0]["chunk_id"] == "drawing_notes_recreated::p04"
    assert "NOTE 4" in pinned[0]["text"]
    assert "129C-" in pinned[0]["text"]
    assert all(item["chunk_id"] not in {
        "drawing_notes_recreated::p02",
        "drawing_notes_recreated::p03",
        "drawing_notes_recreated::p05",
    } for item in pinned)
    assert all(item["source"] != "valve_reference.md" or not item["pinned"] for item in retrieved)
    assert any(item["source"] == "valve_reference.md" for item in retrieved)
