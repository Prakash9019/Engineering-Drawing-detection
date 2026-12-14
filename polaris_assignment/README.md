# Polaris Aviation assignment package

This folder contains an isolated, reproducible BM25 + Gemini RAG experiment and a short write-up draft.

## Why this is isolated

The existing production drawing workflow is a multi-stage P&ID extraction pipeline. The root README states that the current bounded Excel/JSON inputs use deterministic lookups and that vector RAG is not currently used. This assignment package therefore does **not** relabel the production pipeline as RAG or modify its extraction stages. It adds a small retrieval-augmented generation experiment over auditable engineering-document chunks.

## Files

- `rag_trace.py` — paragraph chunking, BM25 retrieval, Gemini generation, JSON trace output, and offline retrieval self-test.
- `corpus/isa_tag_rules.md` — excerpt adapted from the repository's CDCI technical documentation.
- `corpus/drawing_notes_recreated.md` — explicitly recreated sample General Notes block.
- `corpus/valve_reference.md` — explicitly recreated illustrative valve reference.
- `ASSIGNMENT_DRAFT.md` — Polaris's requested structure with placeholders for actual run outputs.

## Run

Install the repository requirements, then from the repository root:

```bash
python polaris_assignment/rag_trace.py --self-test
```

Generate two actual traces (PowerShell):

```powershell
$env:GEMINI_KEY = "YOUR_KEY"
python polaris_assignment/rag_trace.py --query "Which tag formats and loop number lengths are supported for FIT instrument tags?" --top-k 3 --out polaris_assignment/traces/good.json
python polaris_assignment/rag_trace.py --query "What is the normalized tag number for BV-02206?" --top-k 1 --out polaris_assignment/traces/weak.json
```

The runner prints the retrieved chunk text, stable chunk IDs, BM25 scores, and exact Gemini answer. Trace files are local artifacts and are intentionally not committed because they may contain credentials or run-specific data.

## Submission gate

Do not send `ASSIGNMENT_DRAFT.md` until:
1. You have run both queries with a valid Gemini key.
2. You have copied the exact retrieved excerpts and exact answers into the draft.
3. You have confirmed whether the General Notes chunk was actually absent from top-k.
4. You have replaced the ownership placeholder with only work you personally did.
5. You have kept the recreated-data disclosure visible.
