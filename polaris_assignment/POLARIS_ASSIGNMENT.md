# RAG System Case Study: Engineering Drawing & Reference-Document QA

**Candidate:** Loka Surya Prakash Pentakota  
**Role:** Full Stack Engineer – Applied AI and Document Systems  
**Repository / branch:** `Prakash9019/Engineering-Drawing-detection` / `feat/polaris-rag-assignment`

> **Confidentiality and data note:** Production identifiers and proprietary drawing details are not included. `isa_tag_rules.md` is an assignment-focused excerpt from repository technical documentation (`CDCI_TAG_EXTRACTION_DOCUMENTATION.md`, Step 5C). `drawing_notes_recreated.md` and `valve_reference.md` are explicitly recreated illustrative samples, not production drawings, client records, or external-standard quotations. The Unit 129C example is used only to reproduce a document-retrieval failure safely.

## 1. System and my engineering contribution

### Problem

P&ID review and tag-register preparation require an engineer to combine local component/tag information with rules that may be written elsewhere in a drawing's General Notes. A component reference can identify a tag format while a separate drawing-level note governs how that tag is normalized before export. Retrieving only the most lexically similar paragraph can therefore return a plausible but incomplete answer.

### What I worked on

The wider drawing project combines image-processing and vision/OCR stages (including OpenCV, SAHI/tiling, OCR and model-assisted visual extraction), LangGraph orchestration, structured Excel/JSON lookups, and deterministic tag/business-rule validation. My work on the drawing workflow included engineering-tag extraction and validation paths and the integration of the relevant processing stages.

For this assignment, I implemented the isolated `polaris_assignment/` evaluation harness. It:
- splits Markdown source material into paragraph chunks with stable source IDs;
- ranks the complete corpus with BM25, retaining zero-score chunks in the trace;
- selects top-k evidence and sends only that context to an OpenRouter chat-completions model with evidence-only instructions;
- records the exact question, retrieved passages, BM25 scores, pinned status, full ranking, answer, returned model ID, generation ID, and token usage; and
- includes offline tests for a successful retrieval, a reproducible top-k miss, and the governing-note experiment.

The harness is deliberately separate from the existing extraction pipeline. I am not claiming that the production branch was already a vector-RAG system.

### Engineering decision

Known BOM fields and exact tag identifiers are good candidates for deterministic schema/Excel/JSON lookup and regular-expression validation. Free-text standards and detached General Notes need document retrieval because the relevant instruction may not repeat the component identifier. I chose BM25 as a transparent baseline: it is easy to inspect and works well when exact engineering tokens overlap. The experiment demonstrates its limitation when a general rule is phrased without the component's tag tokens.

## 2. Walkthrough 1 — question answered well

**Question**

> Which tag formats and loop number lengths are supported for FIT instrument tags?

**Retrieved evidence**  
Trace: `traces/good.json`; `top_k=3`; BM25; notes pinning disabled.

1. **Rank 1 — `isa_tag_rules::p03`** (`isa_tag_rules.md`), score **7.799554**:
   > The tag syntax validator checks tag formats against 30 regular-expression patterns covering instrument types including FIT, PT, TT, LT, BV, GV, SDV, and PSV. The patterns allow 3–6 digit loop numbers, so they support short tags such as PT-208 and longer tags such as FIT-1001.
2. **Rank 2 — `drawing_notes_recreated::p05`**, score **0.555554**: diagnostic paragraph explaining that the note is stored separately to reproduce a document-level retrieval problem.
3. **Rank 3 — `isa_tag_rules::p02`**, score **0.453194**: source/provenance paragraph identifying the repository documentation excerpt.

The best chunk scored about **14.0×** the second-ranked chunk.

**Answer returned**  
Provider: OpenRouter. Requested model: `openrouter/free`. Returned model: `meta/muse-ember-1.1:free`.

> FIT tags are covered by the validator's 30 regex patterns, allowing 3–6 digit loop numbers, e.g., FIT-1001 [isa_tag_rules::p03].
>
> Evidence sufficiency: Sufficient for FIT support and 3–6 digit loops; no additional FIT-specific formats or governing prefix are stated in the retrieved evidence.

**My judgment**

This answer worked well. The top-ranked evidence directly supports FIT being among the instrument types covered by the 30 regex patterns and the 3–6 digit loop-number range. The answer cites the source chunk and does not invent an additional FIT-specific format or prefix. The two lower-ranked chunks are metadata/diagnostic noise, but they do not change the answer.

## 3. Walkthrough 2 — question that fell short

**Question**  
This is a question over the recreated sample corpus:

> What is the normalized tag number for BV-02206?

**Retrieved evidence**  
Trace: `traces/weak_baseline.json`; `top_k=1`; notes pinning disabled.

- **Retrieved Rank 1 — `valve_reference::p03`** (`valve_reference.md`), score **1.911906**:
  > A BV prefix is used here as the sample project's short identifier for a ball valve. A tag such as BV-02206 contains the component prefix and a numeric sequence. This excerpt does not define area-prefix inheritance; project-specific General Notes govern that normalization step.
- **Missed governing evidence — Rank 5 of 9, `drawing_notes_recreated::p04`**, score **0.442827**:
  > NOTE 4: Unless otherwise noted, all manual and isolation valves in Unit 129C inherit area prefix 129C- before the tag is exported to the maintenance system.

**Answer returned**  
Provider: OpenRouter. Requested model: `openrouter/free`. Returned model: `nvidia/nemotron-3.5-lightning:free`.

> The evidence does not provide the normalized tag number for BV-02206; it only describes the BV prefix format and explicitly states that "project-specific General Notes govern that normalization step," leaving the normalization undefined in the retrieved material. [valve_reference::p03]  
> Sufficiency: Evidence is insufficient, as no normalized tag number or governing normalization rules are supplied.

**My judgment**

The answer fell short of the requested resolution, but its abstention was preferable to hallucinating a prefix. The retrieved passage itself says that General Notes govern normalization. The first failure was therefore upstream of generation: NOTE 4 was rank **#5** and was excluded by the `top_k=1` context cutoff. It would also have been excluded at `top_k=4`.

## 4. Diagnosis and experiment

### Where the pipeline first went wrong

The first observable failure was retrieval/context selection. The component reference matched the query's exact `BV-02206` and normalization wording, so it scored **1.911906** at rank 1. The General Notes rule describes a class of valves in Unit 129C rather than repeating the component identifier, so it scored **0.442827** at rank 5. The generator never received NOTE 4 in the baseline prompt and could not apply it.

Paragraph splitting also separated the drawing/revision header (`drawing_notes_recreated::p03`) from the rule paragraph (`drawing_notes_recreated::p04`). That removes useful drawing and revision context from the rule chunk.

### First experiment: `--pin-notes`

I added a controlled `--pin-notes` path to include the governing General Notes rule in addition to the normal BM25 top-k result.

In the committed `weak_experiment.json`, the context includes:
- `valve_reference::p03`, BM25 **1.911906**; and
- `drawing_notes_recreated::p04` (NOTE 4), BM25 **0.442827**, originally rank 5.

**Answer returned**  
Provider: OpenRouter. Requested model: `openrouter/free`. Returned model: `nvidia/nemotron-3.5-super-vl:free`.

> Normalized tag number: 129C-BV-02206 — per NOTE 4, Unit 129C manual/isolation valves inherit the area prefix 129C- before export (drawing_notes_recreated::p04), and valve_reference::p03 identifies BV-02206 as a ball-valve tag whose normalization is governed by General Notes.
>
> Evidence sufficiency: Partial — the prefix rule and tag are present, but the evidence does not explicitly confirm BV-02206 is a Unit 129C manual/isolation valve, so applying NOTE 4 to this specific tag is inferred rather than explicitly stated.

The experiment produced the expected normalized string, but it did **not** establish that the answer is fully supported for this specific component. The model correctly marked evidence sufficiency as Partial. A structured component record linking `BV-02206` to Unit 129C and the manual/isolation subtype is still missing.

### Residual issues found in the trace

1. **Whole-file pinning injected noise.** The original implementation pinned every paragraph from `drawing_notes_recreated.md`, including the recreated-sample banner (`p02`), drawing/revision header (`p03`) and harness explanation (`p05`). The valve reference paragraph was also marked pinned because it mentions General Notes. These are not all governing rules. I tightened the implementation so only a NOTE-numbered paragraph containing the area-prefix inheritance rule is pinned, and added an offline test asserting that the metadata and harness paragraphs are excluded.
2. **Free-router model variance.** The three historical traces requested `openrouter/free` but returned three different model IDs: `meta/muse-ember-1.1:free`, `nvidia/nemotron-3.5-lightning:free`, and `nvidia/nemotron-3.5-super-vl:free`. Therefore, the baseline-versus-experiment outputs are real observations, but not a same-model controlled comparison. I changed the runner's default to the explicit model slug `meta/muse-ember-1.1:free` and documented that all three traces should use the same explicit `--model` value when rerun for a controlled comparison. The existing trace files remain unchanged historical evidence.

### What would make me reconsider the diagnosis

I would add a structured component-to-drawing record confirming the tag, unit, component subtype, drawing ID and revision; pin only the applicable governing rule; and rerun baseline and experiment with the same fixed model. If the correct rule is demonstrably present in context and the model still fails across a representative set of note-override cases, I would move rule application out of free-form generation and into deterministic rule evaluation/post-processing.

## 5. System boundaries and production roadmap

This assignment harness is a lexical BM25 diagnostic over Markdown excerpts. It is not a complete production document-retrieval architecture. The next engineering steps are:

1. **Hybrid retrieval and reranking:** combine BM25 for exact engineering identifiers with dense embeddings for semantic paraphrases, then rerank candidates.
2. **Layout- and revision-aware evidence:** retain drawing ID, revision, page number, General Notes region, OCR confidence and bounding-box coordinates on each chunk; return citations that open the source page/region.
3. **Structured component linkage:** index detector/OCR outputs such as tag, component type, unit and revision association alongside document chunks so applicability is checked rather than inferred.
4. **Authorization-scoped retrieval:** apply tenant, project and security filters before candidate retrieval/scoring; never globally pin notes across unrelated drawings or tenants.

Exceptions (for example, “except bypass valves”), conflicting revisions and drawing-specific applicability also need explicit rule precedence and validation. The LLM should explain the evidence, not invent applicability or replace deterministic engineering rules.

## 6. Reproduction

From the repository root in PowerShell:

```powershell
python -m pytest -q polaris_assignment/test_rag_trace.py
python polaris_assignment/rag_trace.py --self-test

$env:OPENROUTER_API_KEY = "YOUR_OPENROUTER_API_KEY"
$env:OPENROUTER_MODEL = "meta/muse-ember-1.1:free"

python polaris_assignment/rag_trace.py --query "Which tag formats and loop number lengths are supported for FIT instrument tags?" --top-k 3 --model meta/muse-ember-1.1:free --out polaris_assignment/traces/good.json
python polaris_assignment/rag_trace.py --query "What is the normalized tag number for BV-02206?" --top-k 1 --model meta/muse-ember-1.1:free --out polaris_assignment/traces/weak_baseline.json
python polaris_assignment/rag_trace.py --query "What is the normalized tag number for BV-02206?" --top-k 1 --pin-notes --model meta/muse-ember-1.1:free --out polaris_assignment/traces/weak_experiment.json
```

The three committed JSON files are the historical runs analyzed above. Regenerating them with the explicit model slug will create a more controlled comparison; replace the historical evidence only after reviewing the new outputs. Keep `OPENROUTER_API_KEY` in the local environment and out of source control.


## 7. PDF-backed hybrid retrieval extension

The original three Markdown documents remain the source of the historical walkthrough traces above. A separate PDF-backed evaluation path was added so those observations are not silently replaced by newly generated sample data.

- build_sample_pdfs.py generates four multi-page PDFs with visible RECREATED SAMPLE DATA watermarks: a tag-rule reference, PID-402 Rev A marked SUPERSEDED, PID-402 Rev B marked AFC with component register and governing notes on separate pages, and an admin-only commercial fixture.
- retriever.py parses PDFs with page metadata and fuses BM25 and vector ranks using RRF (k=60). Sentence Transformers can be enabled explicitly; the offline default is a deterministic hashed character-ngram vector fallback, not a semantic embedding model.
- Role ACL and latest-revision filters run before scoring. Selective note pinning is restricted to governing-rule chunks for an active AFC drawing/revision represented in the retrieved component context.
- eval_suite.py --offline evaluates 12 golden queries and reports Context Recall@3, MRR, Context Precision@3, stale-revision leakage and ACL leakage for an intentionally unfiltered baseline versus the upgraded path.
- Trace output records PDF parse, pre-filter, hybrid retrieval, LLM and total latency; token usage; and estimated cost only when explicit per-million token rates are configured. Langfuse integration is optional and degrades to local traces when unavailable.

**Measurement integrity:** evaluation JSON is generated by running the harness; no metric values are fabricated in this report. Offline metrics are retrieval/security measurements, not formal RAGAS scores. Optional LLM probes expose a lexical faithfulness proxy and expected-term coverage, which must not be described as RAGAS. The hashed-ngram fallback is not equivalent to semantic embeddings. No concurrency load test, p95 latency SLA or production authorization deployment is claimed.

**Reproduction:** install polaris_assignment/requirements.txt, run python polaris_assignment/build_sample_pdfs.py, then python -m pytest -q polaris_assignment/test_rag_trace.py and python polaris_assignment/eval_suite.py --offline. The generated traces/eval_metrics.json is the source of truth for the quantitative comparison. For optional answer probes, set a rotated OPENROUTER_API_KEY locally and run python polaris_assignment/eval_suite.py --with-llm --model meta/muse-ember-1.1:free. Never commit the key.

## 8. Production scaling considerations

For a real deployment, asynchronous workers should parse each uploaded PDF once and persist immutable document/revision metadata, page and bounding-box provenance, OCR confidence, and ACL labels. Retrieval should enforce project and role predicates at the storage/query layer before candidate scoring. Stateless FastAPI replicas, queue-based ingestion, bounded evidence windows, caching of embeddings and drawing-scoped governing rules, rate limits, and streaming generation are reasonable scale-out controls. Deterministic applicability checks must link tag, unit, subtype, drawing and revision before a note is applied. These are architecture recommendations, not benchmark results from this assignment fixture.
