# Engineering-document RAG: retrieval and grounding case study

**Candidate:** Loka Surya Prakash Pentakota  
**Role:** Full Stack Engineer — Applied AI and Document Systems  
**Status:** Working draft — replace every `[RUN OUTPUT REQUIRED]` field with an actual trace before submitting.

> **Data and scope note:** This repository's current production drawing workflow is primarily a multi-stage extraction and validation pipeline. Its README explicitly says the bounded Excel/JSON path uses deterministic lookups rather than vector RAG. This assignment branch adds an isolated BM25 + Gemini retrieval demonstration over engineering-document excerpts so the retrieval behavior can be inspected. The Unit 129C General Notes and BV-02206 examples are recreated sample data, not production client records. Do not describe the isolated demo as a production deployment.

## 1. What I built and what I personally implemented

The underlying project automates P&ID drawing interpretation and tag-register preparation. The documented pipeline combines Gemini vision, Tesseract OCR, OpenCV geometry, structured Excel inputs, deterministic validation, and a 12-stage LangGraph workflow. It also has a FastAPI service/worker boundary and a Next.js review dashboard.

My contribution in the drawing workflow includes [EDIT TO MATCH YOUR OWN VERIFIED OWNERSHIP: name the stages/modules you personally implemented, the UI/API work you personally owned, and one engineering decision]. One documented engineering decision is to keep the full-drawing hierarchy extraction separate from the cloud-scoped revision deliverable path; the repository's AGENTS.md describes this as a two-track invariant.

For this assignment branch, I added a small, isolated retrieval experiment: Markdown source paragraphs are chunked with source IDs, ranked with BM25, and passed to Gemini with an evidence-only prompt. The trace records the question, retrieved chunk text, rank/score, model, and answer. This makes retrieval misses visible without changing the production extraction workflow.

**Important distinction:** this demo uses lexical BM25 retrieval; it is not a vector-embedding retriever and is not the production pipeline's retrieval architecture.

## 2. Question answered well

**Question:**  
"Which tag formats and loop number lengths are supported for FIT instrument tags?"

**Retrieved evidence:**  
[RUN OUTPUT REQUIRED — paste the exact retrieved chunk IDs, source filenames, BM25 scores, and complete excerpt from the JSON trace.]

**Answer:**  
[RUN OUTPUT REQUIRED — paste the exact Gemini answer.]

**My judgment:**  
[Compare each answer claim against the retrieved excerpt. State only what the source supports. The source excerpt documents FIT among the supported prefixes and a 3–6 digit loop-number range.]

## 3. Question that fell short

**Question:**  
"What is the normalized tag number for BV-02206?"

**Retrieved evidence:**  
[RUN OUTPUT REQUIRED — paste the exact top-k trace. Confirm whether the General Notes chunk was absent or ranked below the cutoff. Do not assume this until you inspect the trace.]

**Answer:**  
[RUN OUTPUT REQUIRED — paste the exact Gemini answer.]

**My judgment:**  
The sample corpus separates the symbol/tag reference from a recreated General Notes block. The General Notes block says that manual and isolation valves in Unit 129C inherit the `129C-` area prefix. If the query retrieves the BV identifier rule but not that governing note, the evidence is insufficient to determine the normalized tag. The expected sample normalization would be `129C-BV-02206`, but this is a recreated example, not a production drawing result.

## 4. Investigation of the weaker answer

**Where it first went wrong:**  
[RUN OUTPUT REQUIRED — identify the first failing stage from the trace. If the governing note is not among the retrieved chunks, the first observed failure is candidate retrieval/ranking, before generation. If the note is present, investigate prompt use or rule application instead.]

**Observation:**  
[RUN OUTPUT REQUIRED — cite the returned chunk IDs and scores. Include the note chunk's rank if it appears outside top-k.]

**First experiment:**  
Compare the baseline BM25 result with a document-aware retrieval variant that always includes governing `General Notes` and `Title Block` chunks for the selected drawing alongside the normal top-k results. Keep the question, corpus, model, and generation prompt fixed. Measure whether the governing note is present in context and whether the normalized tag is exact.

**What would make me reconsider:**  
If the governing note is present in the prompt on every run but the answer still omits the prefix, retrieval is no longer the leading explanation; I would investigate instruction adherence and deterministic rule application/post-processing. If adding the note fixes the answer consistently, the evidence supports a retrieval-context failure.

## 5. Reproduction

From the repository root:

```powershell
python polaris_assignment/rag_trace.py --self-test
$env:GEMINI_KEY = "YOUR_KEY"
python polaris_assignment/rag_trace.py --query "Which tag formats and loop number lengths are supported for FIT instrument tags?" --top-k 3 --out polaris_assignment/traces/good.json
python polaris_assignment/rag_trace.py --query "What is the normalized tag number for BV-02206?" --top-k 1 --out polaris_assignment/traces/weak.json
```

Before submitting, inspect both JSON files and replace all `[RUN OUTPUT REQUIRED]` sections above. Keep the recreated-data notice. Do not submit this draft with placeholders.
