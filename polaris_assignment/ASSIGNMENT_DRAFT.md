# Engineering-document RAG: retrieval and grounding case study

**Candidate:** Loka Surya Prakash Pentakota  
**Role:** Full Stack Engineer — Applied AI and Document Systems

> **Scope and data disclosure:** The production drawing repository contains a multi-stage P&ID extraction/validation workflow. Its bounded Excel/JSON path uses deterministic lookups; this submission does not claim that the production system was already a RAG application. The BM25 + OpenRouter retriever described below is an isolated assignment experiment added under `polaris_assignment/`. The Unit 129C General Notes and BV-02206 records are recreated sample data, not production/client records.

## 1. System and my contribution

The drawing project supports P&ID interpretation and tag-register preparation through a pipeline documented as using OpenRouter vision, OCR, OpenCV/image processing, structured Excel inputs, deterministic validation, LangGraph orchestration, a FastAPI service boundary, and a Next.js review interface.

**My verified personal contribution:** [Replace with the modules, stages, API/UI work, and engineering decisions you personally implemented. Do not claim team work as sole ownership.]

For this assignment, I implemented an isolated document-retrieval experiment. It splits Markdown source material into paragraph chunks with stable source IDs, ranks them using BM25, selects top-k evidence, and passes that evidence to an OpenRouter-hosted model under an evidence-only instruction. Each JSON trace records the question, retrieved text, source IDs, scores, pinned status, complete ranking (including zero-overlap chunks), and exact model answer.

**Engineering decision:** deterministic lookup remains appropriate for bounded structured BOM/Excel fields where keys and schemas are known. Unstructured engineering rules and drawing General Notes require document retrieval because relevant governing instructions may be expressed separately from the component tag. BM25 is a transparent baseline for exact identifiers; the experiment also demonstrates that lexical overlap alone does not guarantee retrieval of a detached global note.

## 2. Question that worked well

**Question:**  
“Which tag formats and loop number lengths are supported for FIT instrument tags?”

**Retrieved evidence:**  
[Paste verbatim chunk text, source/chunk ID, rank, and BM25 score from `traces/good.json`.]

**Answer:**  
[Paste the exact OpenRouter model answer from `traces/good.json`.]

**My judgment:**  
[Check every claim against the retrieved excerpt. The source excerpt lists FIT among supported instrument types and describes 3–6 digit loop numbers. State whether the answer stayed within that evidence and cite the chunk ID.]

## 3. Question that fell short

**Question:**  
“What is the normalized tag number for BV-02206?”

**Retrieved evidence:**  
[Paste the exact top-k evidence from `traces/weak_baseline.json`. Also report the General Notes chunk's rank and score from `all_ranked_scores`.]

**Answer:**  
[Paste the exact OpenRouter model answer from `traces/weak_baseline.json`.]

**My judgment:**  
[Explain whether the answer correctly refused to infer a prefix or gave an unsupported result. The sample General Notes rule says manual and isolation valves in Unit 129C inherit the `129C-` prefix. The sample expected normalized value is `129C-BV-02206`, but only when both the component reference and governing note are available.]

## 4. Investigation and first experiment

**Where it first went wrong:**  
[Use the baseline trace to identify the first observed failure. If the General Notes chunk is outside top-k, this is a retrieval/context-selection failure before generation. Do not call it a generation failure unless the note was actually in the prompt.]

**Evidence:**  
[Report the exact rank and score of the General Notes chunk, plus the baseline top-k source and score. Explain the lexical mismatch between the component identifier and the detached note wording only if the trace supports it.]

**First experiment — pin governing notes:**  
I added `--pin-notes` to include the governing General Notes chunk alongside normal BM25 top-k results. The same query, corpus, model, and generation prompt are used; the only intended change is the added governing-note context.

**Experiment result:**  
[Paste the exact retrieved context and OpenRouter model answer from `traces/weak_experiment.json`. Compare baseline and experiment. State whether the answer included `129C-` and whether it cited the governing note. Do not claim the fix worked unless the trace shows it.]

**What would make me reconsider:**  
If the General Notes chunk is present in the actual prompt but OpenRouter still omits the prefix, retrieval is not the primary bottleneck. I would test deterministic rule extraction/application or a post-retrieval normalization step. If the note is not present, I would investigate document scoping, chunking, ranking, and retrieval filters first.

**What still fails / limitations:**  
This fixture does not yet solve exceptions such as “except bypass valves,” conflicting notes across revisions, or drawing-specific applicability. A production solution must scope notes by drawing ID, revision, document type, and user authorization; globally pinning every General Notes chunk would risk cross-document contamination.

## 6. Limitations and production roadmap

This assignment harness is intentionally a lexical BM25 diagnostic, not the production document architecture. BM25 is strong when exact engineering identifiers and terminology overlap, but lexical retrieval can miss semantic paraphrases with little token overlap. The harness does not yet combine keyword retrieval with dense embeddings or a reranker. Its Markdown chunks also do not carry page numbers, bounding boxes, OCR confidence, source-document revision lineage, or clickable page-level citations. The sample CLI does not implement document-level ACL/authorization filtering; `--pin-notes` is deliberately a controlled fixture experiment and must not be used globally across tenants or unrelated drawings.

For production, I would retain exact-match/structured lookup for known tag and BOM fields, then use hybrid BM25 + dense retrieval for unstructured notes and specifications. Each chunk should inherit immutable document ID, drawing ID, revision, page number, region/bounding-box coordinates, extraction method, and ACL metadata. Apply authorization and drawing/revision filters before retrieval, rerank the candidate set, and return citations that open the exact source page/region. Conflicting revisions and exceptions should be handled through explicit rule precedence and validation rather than relying on the language model to infer precedence.

## 5. Reproduction

From the repository root:

```powershell
python polaris_assignment/rag_trace.py --self-test
pytest -q polaris_assignment/test_rag_trace.py

$env:GEMINI_KEY = "YOUR_GEMINI_API_KEY"
python polaris_assignment/rag_trace.py --query "Which tag formats and loop number lengths are supported for FIT instrument tags?" --top-k 3 --out polaris_assignment/traces/good.json
python polaris_assignment/rag_trace.py --query "What is the normalized tag number for BV-02206?" --top-k 1 --out polaris_assignment/traces/weak_baseline.json
python polaris_assignment/rag_trace.py --query "What is the normalized tag number for BV-02206?" --top-k 1 --pin-notes --out polaris_assignment/traces/weak_experiment.json
```

All model answers and scores in this report must be copied from these actual run artifacts. Recreated sample content is clearly labelled and must not be represented as a production drawing or client record.
