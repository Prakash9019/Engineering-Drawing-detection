# Polaris Aviation — PDF-backed RAG evaluation harness

A bounded, reproducible engineering-document retrieval experiment. It does not replace or claim to be the production drawing extraction pipeline.

## Windows PowerShell quick start

From the repository root:

    python -m pip install -r polaris_assignment/requirements.txt
    python polaris_assignment/build_sample_pdfs.py
    python -m pytest -q polaris_assignment/test_rag_trace.py
    python polaris_assignment/eval_suite.py --offline
    # Optional: requires OPENROUTER_API_KEY; uses the same explicit model slug
    python polaris_assignment/eval_suite.py --with-llm --model meta/muse-ember-1.1:free

The PDF builder creates four watermarked synthetic multi-page documents and a documents.json manifest: a four-page ISA-style tag fixture; PID-402 Rev A marked SUPERSEDED with the obsolete 129A- note; PID-402 Rev B marked AFC with component data on page 1 and governing General Notes on page 2; and an admin-only synthetic commercial schedule. These are recreated sample data, not real client drawings or official standards.

## Retrieval

ACL and revision filters are applied before scoring. The hybrid rank fuses BM25 (exact engineering identifiers) with vector similarity using Reciprocal Rank Fusion (k=60). If sentence-transformers is installed and POLARIS_USE_SENTENCE_TRANSFORMERS=1, a local model is used. Otherwise a deterministic hashed character-ngram vector fallback is used; this fallback is reproducible lexical vector similarity, not a semantic embedding model. The CI path never downloads a model.

Selective note pinning only adds governing_rule chunks for the same active AFC drawing and revision represented in the top-k context. Superseded notes and unrelated drawings cannot be pinned. Retrieved PDF text is isolated in retrieved_evidence delimiters and treated as untrusted input.

## Evaluation

eval_suite.py --offline writes traces/eval_metrics.json with Context Recall@3, MRR, Context Precision@3, stale-revision leakage and ACL leakage for an intentionally unfiltered baseline and the upgraded path. These are deterministic retrieval/security metrics, not RAGAS or LLM-as-judge scores. Do not hand-author metric values. Optional --with-llm runs 12 OpenRouter answer probes and records an explicitly labelled lexical faithfulness proxy plus expected-term coverage; this is not formal RAGAS.

## Production considerations

A production system should use asynchronous PDF ingestion, immutable revision records, database-enforced ACL predicates before retrieval, drawing/page/bounding-box citations, and deterministic component-to-drawing applicability checks. Stateless API replicas, bounded context windows, caching, rate limits and queued ingestion are scaling options. No concurrency load test or p95 SLA is claimed by this fixture.

## Assignment report export

After reviewing the regenerated eval metrics and updating POLARIS_ASSIGNMENT.md with the measured values, regenerate the submission PDF from the Markdown:

    python polaris_assignment/export_assignment_pdf.py

The exporter writes Loka_Surya_Prakash_Pentakota_Polaris_Aviation_RAG_Assignment.pdf beside the report. Review page count and layout before emailing it.
