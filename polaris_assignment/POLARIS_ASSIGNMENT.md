# Engineering Document Intelligence: Hybrid RAG with Revision-Aware Retrieval

**Candidate:** Loka Surya Prakash Pentakota  
**Role:** Full Stack Engineer – Applied AI and Document Systems  
**Repository:** `Prakash9019/Engineering-Drawing-detection`  
**Assignment branch:** `feat/polaris-rag-assignment`

> **Data and confidentiality note:** All four PDFs in `polaris_assignment/pdfs/` are generated, watermarked synthetic fixtures. PID-402, BV-02206, Unit 129C, revision labels, and the restricted commercial schedule are illustrative sample data—not production drawings, client records, or official engineering standards. The ISA-style reference is also a synthetic training fixture. No confidential production drawing content is included.

## 1. Problem and my contribution

### Problem

Engineering document questions often require combining evidence that is separated across pages and document sections. A component register may identify a tag, unit, and component type on one page, while a General Notes section on another page defines a prefix or exception. A useful assistant must retrieve both pieces, respect drawing revision and user permissions, and show exactly which pages support its answer.

A language model by itself cannot reliably know which revision is current, which user may access a document, or whether a note applies to a particular component. The system therefore retrieves and filters source evidence before asking the model to answer.

### What I personally implemented

The existing drawing application and the assignment harness are separate pieces of the repository:

- The wider drawing workflow contains image-processing and vision/OCR stages, including OpenCV, SAHI/tiling, OCR and model-assisted extraction, LangGraph orchestration, structured Excel/JSON lookups, and deterministic tag/business-rule validation. My work on that workflow included engineering-tag extraction and validation paths and integration of the relevant processing stages.
- For this assignment, I added the isolated `polaris_assignment/` package. It generates and ingests a reproducible multi-page PDF corpus, preserves page and document metadata, performs hybrid retrieval, applies revision and role filters before scoring, selectively adds governing notes, calls OpenRouter for evidence-grounded answers, and records evaluation/trace output.
- I added offline tests and a 12-question evaluation dataset. The assignment package does not replace or modify the existing production drawing workflow on `main`.

### Why RAG instead of sending the whole document to an LLM?

Sending a full PDF to an LLM on every question is expensive, increases irrelevant context, and does not itself enforce revision or access rules. RAG narrows the context to relevant passages, preserves page-level provenance, and allows the application to apply ACL and revision filters before generation. Deterministic checks remain preferable for exact identifiers and engineering rules; the LLM is used to explain retrieved evidence, not to invent applicability.

## 2. Architecture implemented

```text
Synthetic multi-page PDF corpus
        |
        v
PDF parsing (pypdf) + page-aware chunking
        |
        v
Chunk metadata
(doc_id, drawing_id, revision, status, page,
 section_type, allowed_roles, text)
        |
        v
Pre-retrieval filters
(role/ACL + latest active revision)
        |
        v
Parallel ranking
BM25 keyword ranking + vector-similarity ranking
        |
        v
Reciprocal Rank Fusion (RRF, k=60)
        |
        v
Top-K evidence + optional drawing-scoped
governing-rule pinning
        |
        v
Evidence-delimited OpenRouter prompt
        |
        v
Answer + evidence sufficiency + trace JSON
```

### Retrieval details and honest scope

- **BM25** helps match exact engineering identifiers such as `FIT`, `PT-208`, and `BV-02206`.
- **Vector similarity** provides a second ranking. The committed evaluation trace uses `hashed-char-ngram-fallback`: a deterministic hashed character-ngram vectorizer. It is not a pretrained semantic embedding model.
- **RRF** combines the two ranked lists using `1 / (60 + rank)` from each retriever. It fuses ranks; it does not understand engineering rule applicability.
- **Optional semantic backend:** the code can use Sentence Transformers when explicitly enabled with `POLARIS_USE_SENTENCE_TRANSFORMERS=1`. That backend was not used for the committed evaluation numbers.
- **Pre-filtering:** engineer-role ACL and latest drawing revision filters run before ranking. This prevents restricted or superseded chunks from occupying the normal retrieval window.
- **Selective note pinning:** with pinning enabled, applicable `governing_rule` chunks for the active AFC drawing/revision are added to the top-K evidence. Consequently, the final context can contain more than K chunks.
- **Generation:** retrieved PDF text is placed inside explicit evidence delimiters and treated as untrusted source content. The answer is generated through OpenRouter using one explicit model slug for the committed LLM evaluation: `meta/muse-ember-1.1:free`.

This is a PDF-backed hybrid RAG evaluation harness, not a deployed production document platform. It does not yet provide a browser UI, persistent vector database, production identity integration, OCR for scanned PDFs, or a load-tested API service.

## 3. The sample documents and why each exists

All PDFs are created by `build_sample_pdfs.py` and carry a visible `RECREATED SAMPLE DATA` watermark. Their purpose is to make the retrieval problem reproducible without exposing client documents.

| PDF | Contents | Why it is included |
|---|---|---|
| `ISA51_Tag_Standard_v2.pdf` (4 pages) | Synthetic tag families, loop-number rules, source-tag preservation, MBOM mapping, review rules and note precedence | Tests ordinary engineering-reference questions and source provenance |
| `PID_402_RevA_Superseded.pdf` (2 pages) | Old component register and historical `129A-` note; status `SUPERSEDED` | Creates a stale-revision trap and tests version filtering |
| `PID_402_RevB_AFC.pdf` (2 pages) | Active component register on page 1; General Notes NOTE 4 and NOTE 5 on page 2 | Tests retrieval across pages, governing-rule pinning and exceptions |
| `Restricted_Client_Spec_v1.pdf` (2 pages) | Synthetic commercial values; admin-only access | Tests that an engineer cannot retrieve restricted material |

The accompanying `documents.json` manifest assigns each PDF a document ID, drawing ID, revision, status, allowed roles and page section types. These fields are used by ingestion and pre-retrieval filtering; they are not decorative metadata.

## 4. Walkthrough 1 — answer worked well (D02)

**Question actually evaluated**

> How is BV-02206 normalized before maintenance export on the active PID-402 drawing?

**Configuration**

- Dataset case: `D02`
- Top-K: 3, engineer role, latest-revision filtering enabled, selective governing-note pinning enabled.
- Retrieval: BM25 + hashed character-ngram vector similarity, fused with RRF (`k=60`).
- Vector backend recorded in trace: `hashed-char-ngram-fallback`.
- Returned OpenRouter model: `meta/muse-ember-1.1:free`.
- Trace source: `traces/eval_metrics.json`, `upgraded_filtered_pinned.query_results[D02]`.

**Retrieved evidence**

The trace records these six selected chunk IDs (the three normal top-K results plus applicable pinned notes):

1. `PID-402-REVB:p01:c02` — component register, page 1.
2. `ISA51-TAG-V2:p02:c03` — tag-reference passage, page 2.
3. `ISA51-TAG-V2:p03:c02` — tag-reference passage, page 3.
4. `PID-402-REVB:p02:c02` — NOTE 4, page 2.
5. `PID-402-REVB:p02:c03` — NOTE 5, page 2.
6. `PID-402-REVB:p02:c01` — General Notes heading/context, page 2.

The key source excerpts are:

> COMPONENT: BV-02206 | UNIT: 129C | TYPE: Manual Isolation Valve | IN_HOLD_CLOUD: False  
> — PID-402 Rev B, component register, page 1.

> NOTE 4: Unless otherwise noted, all manual and isolation valves in Unit 129C inherit area prefix 129C- before the tag is exported to the maintenance system.  
> — PID-402 Rev B, General Notes, page 2.

> NOTE 5: Bypass valves are excluded from NOTE 4 and retain their drawing-specific tag unless another approved note applies.  
> — PID-402 Rev B, General Notes, page 2.

**Answer returned by OpenRouter (verbatim)**

> **Answer:** On PID-402 Revision B, AFC, BV-02206 is listed as Unit 129C, Type: Manual Isolation Valve [PID-402-REVB:p01:c02, p.1]. NOTE 4 states manual and isolation valves in Unit 129C inherit area prefix `129C-` before maintenance-system export [PID-402-REVB:p02:c02, p.2]. Normalized tag: **129C-BV-02206**, with the original source tag preserved separately [ISA51-TAG-V2:p02:c03, p.2].
>
> **Evidence-sufficiency:** Sufficient on explicit links for drawing/revision, unit, and type. No explicit evidence links BV-02206 to the bypass-valve subtype excluded by NOTE 5 [PID-402-REVB:p02:c03, p.2]; applicability is based only on the explicit register fields, not inference from the BV prefix.

**My judgment**

This is the stronger result. The answer joins the component register on page 1 with the governing rule on page 2. It also acknowledges NOTE 5 rather than silently ignoring the exception. The register explicitly supplies the unit and component type, so the model does not need to infer applicability from the `BV` prefix.

The trace reports expected-term coverage of 1.0 for this question. Its lexical faithfulness proxy is 0.575; that proxy is a simple token-overlap diagnostic, not a formal RAGAS faithfulness score. I would review the source citations and rule applicability rather than treating either proxy as a complete measure of answer quality.

## 5. Walkthrough 2 — answer fell short (V02)

**Question actually evaluated**

> Does the active Revision B drawing replace the old 129A prefix note?

**Configuration**

Same top-K, role, latest-revision filter, pinning configuration, vector backend and returned model as D02.  
Trace source: `traces/eval_metrics.json`, `upgraded_filtered_pinned.query_results[V02]`.

**Retrieved evidence**

The trace records:

- `PID-402-REVB:p01:c02` — active Revision B component register, page 1.
- `PID-402-REVB:p02:c01` — General Notes heading/context, page 2.
- `PID-402-REVB:p02:c02` — NOTE 4, page 2.
- `PID-402-REVB:p02:c03` — NOTE 5, page 2.
- Three ISA reference chunks, including a rule requiring drawing ID, revision, unit and component applicability to be established before applying a note.

The active document says:

> DRAWING: PID-402 | REVISION: B | STATUS: AFC (Approved for Construction)  
> — PID-402 Rev B, page 1.

> NOTE 4: Unless otherwise noted, all manual and isolation valves in Unit 129C inherit area prefix 129C- before the tag is exported to the maintenance system.  
> — PID-402 Rev B, page 2.

The superseded Revision A PDF contains the historical passage:

> NOTE 2: In this superseded sample revision, valves in Unit 129C used the historical area prefix 129A- before maintenance export.  
> — PID-402 Rev A, page 2.

**Important retrieval observation:** Revision A is not in the V02 retrieved context. The latest-revision pre-filter excludes it before scoring. This is expected behavior for a current-instruction query, but it limits the system's ability to answer a historical comparison question.

**Answer returned by OpenRouter (verbatim)**

> **Answer:** Cannot be determined from the supplied evidence.
>
> **Evidence-sufficiency:** Insufficient. The evidence establishes PID-402 Revision B, AFC [PID-402-REVB:p01:c02, page 1], with NOTE 4 stating manual and isolation valves in Unit 129C inherit prefix `129C-` [PID-402-REVB:p02:c02, page 2]. No chunk mentions a 129A prefix note or explicitly states Revision B supersedes/replaces it. The missing link is an explicit supersession statement connecting Revision B to the old 129A note.

**My judgment**

The answer's abstention is safer than claiming that Revision B formally supersedes a specific Revision A note without evidence. The first limitation is the retrieval policy: latest-only filtering removes Revision A before retrieval, although the question explicitly asks about an older instruction. The second limitation is the document metadata/content: the active document does not carry an explicit `supersedes_revision` or note-level replacement relationship.

This is a different failure from D02. D02 needed a detached rule from another page in the same active revision; selective note pinning solved that evidence-discovery problem. V02 asks for a cross-revision relationship, which cannot be established from the active revision alone.

### First experiment I would run next

Add a separate, permission-checked revision-comparison path for questions containing terms such as “replace”, “supersede”, “previous revision” or “old note”. It would retrieve the active revision and its authorized predecessor, preserve their statuses, and compare the relevant note sections. I would add explicit manifest fields such as:

```json
{
  "drawing_id": "PID-402",
  "revision": "B",
  "status": "AFC",
  "supersedes_revision": "A",
  "supersedes_note_ids": ["NOTE 2"]
}
```

Then rerun V02 with the same model and compare the evidence and answer. The normal current-revision path would continue to exclude superseded material; only the explicit revision-comparison path would retrieve it. If both revisions are present and the model still cannot explain the relationship, I would implement deterministic note-diff/supersession resolution and use the LLM only to explain the result.

## 6. Quantitative evaluation

The committed `traces/eval_metrics.json` contains a 12-query offline retrieval/security benchmark. Ten queries have expected relevant documents and are used for Context Recall@3, MRR and Context Precision@3. Two version-trap queries measure stale-revision leakage; two ACL-trap queries measure restricted-document leakage.

| Metric | Unfiltered hybrid baseline | Upgraded hybrid path |
|---|---:|---:|
| Context Recall@3 (10 relevance queries) | 100% | 100% |
| MRR (10 relevance queries) | 0.7667 | 0.9500 |
| Context Precision@3 (10 relevance queries) | 60.00% | 79.83% |
| Stale-revision leakage (version traps) | 100% | 0% |
| ACL leakage (ACL traps) | 100% | 0% |

**What the comparison means:** both modes use BM25 + vector-rank fusion. The baseline intentionally disables pre-retrieval filtering and governing-note pinning. The upgraded path applies engineer-role ACL and latest-revision filters before scoring, then selectively pins applicable governing notes. Recall remains 100% on this small fixture, while ranking quality improves and the two security/version leakage checks fall to zero on the defined trap cases.

**Measurement limits:** these are deterministic results on four synthetic PDFs and 12 authored questions, not a production benchmark. The vector backend recorded in the evaluation is the hashed character-ngram fallback, not MiniLM or another semantic embedding model. The lexical faithfulness proxy and expected-term coverage in optional LLM probes are not formal RAGAS metrics or human evaluation. No concurrency load test, p95 SLA, or production ACL deployment is claimed.

## 7. Observability, limitations and production direction

Each trace records the query, selected chunk IDs and text, complete ranking information, vector backend, pre-filter and retrieval timing, PDF parsing time, LLM timing when generated, token usage, model ID and answer. OpenRouter cost is recorded only when explicit per-token pricing is configured. Langfuse is optional and should degrade to local JSON traces when credentials are absent.

The current package is a focused, reproducible assignment harness. Production hardening would include:

1. OCR and layout-aware extraction for scanned PDFs, including bounding boxes and extraction confidence.
2. Persistent storage such as PostgreSQL/pgvector or Qdrant, with database-enforced project and role predicates.
3. Immutable revision lineage and explicit supersession relationships.
4. Component-to-drawing linkage checks before applying General Notes, including exception handling such as NOTE 5.
5. A FastAPI service and React/TypeScript interface for document upload, cited answers and source-page navigation.
6. Background ingestion workers, idempotent imports, bounded context, caching, rate limits and load testing.

These are proposed production steps, not features or performance guarantees claimed by this assignment.

## 8. Reproduction

From the repository root in Windows PowerShell:

```powershell
python -m pip install -r polaris_assignment/requirements.txt
python polaris_assignment/build_sample_pdfs.py
python -m pytest -q polaris_assignment/test_rag_trace.py
python polaris_assignment/eval_suite.py --offline

# Optional: regenerates the 12 upgraded-path LLM probes.
# Keep the key local; never commit it.
$env:OPENROUTER_API_KEY = "YOUR_OPENROUTER_API_KEY"
python polaris_assignment/eval_suite.py --with-llm --model meta/muse-ember-1.1:free

# Export the reviewed Markdown report to PDF.
python polaris_assignment/export_assignment_pdf.py
```

The committed `traces/eval_metrics.json` is the source of the metrics in this report. Re-running the LLM evaluation may produce different wording or outputs; replace quoted answers only after inspecting the newly generated JSON. Keep `OPENROUTER_API_KEY` in the local environment and out of source control.
