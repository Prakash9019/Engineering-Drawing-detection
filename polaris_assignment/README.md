# Polaris Aviation assignment package

An isolated, reproducible BM25 + OpenRouter retrieval experiment. The existing production P&ID workflow remains unchanged; its bounded Excel/JSON path uses deterministic lookups rather than vector RAG.

## Components

- `rag_trace.py`: paragraph chunking, full BM25 ranking (including zero-score chunks), top-k context selection, optional rule-paragraph-only General Notes pinning, OpenRouter chat-completion generation, JSON trace output, and offline self-test.
- `test_rag_trace.py`: offline pytest cases for the good query, baseline miss, and selective governing-rule pinning (including assertions that metadata and harness paragraphs are not pinned).
- `corpus/`: an engineering tag-rule excerpt and explicitly recreated sample drawing notes / valve reference.
- `POLARIS_ASSIGNMENT.md`: evidence-based assignment report built from the three committed OpenRouter trace artifacts.

## Offline verification

From the repository root:

```bash
python polaris_assignment/rag_trace.py --self-test
pytest -q polaris_assignment/test_rag_trace.py
```

Or from this directory, run pytest with `PYTHONPATH=.`.

## OpenRouter traces (PowerShell, from repository root)

```powershell
$env:OPENROUTER_API_KEY = "YOUR_OPENROUTER_API_KEY"
$env:OPENROUTER_MODEL = "meta/muse-ember-1.1:free"
python polaris_assignment/rag_trace.py --query "Which tag formats and loop number lengths are supported for FIT instrument tags?" --top-k 3 --model meta/muse-ember-1.1:free --out polaris_assignment/traces/good.json
python polaris_assignment/rag_trace.py --query "What is the normalized tag number for BV-02206?" --top-k 1 --model meta/muse-ember-1.1:free --out polaris_assignment/traces/weak_baseline.json
python polaris_assignment/rag_trace.py --query "What is the normalized tag number for BV-02206?" --top-k 1 --pin-notes --model meta/muse-ember-1.1:free --out polaris_assignment/traces/weak_experiment.json
```

Every trace stores the exact retrieved context, its pinned status, the full ranked list (including zero-overlap chunks), the model answer, and a recreated-data notice. The traces require a valid OpenRouter key and must be generated from real runs; do not fabricate or hand-author them.

## Important limitations

This experiment uses lexical BM25, not embeddings or a vector database. `--pin-notes` is a controlled retrieval experiment that pins only NOTE-numbered paragraphs containing the sample area-prefix inheritance rule. A production implementation should scope governing notes by drawing ID, revision, permissions, and document type.

The sample Unit 129C rule and BV-02206 tag are recreated examples, not production/client evidence.


## OpenRouter configuration

The runner sends a standard chat-completions request to `https://openrouter.ai/api/v1/chat/completions` using Python's standard library. Set `OPENROUTER_API_KEY` locally; never put the key in source control. The default model is `meta/muse-ember-1.1:free` to avoid the cross-model selection performed by `openrouter/free`. You can override it with `OPENROUTER_MODEL` or `--model provider/model-slug`. Free model availability and rate limits can vary. No additional OpenRouter SDK is required. Use the same explicit model slug for all three traces when conducting a controlled baseline-versus-experiment comparison. The three committed historical traces were generated through `openrouter/free` and therefore returned different models; the report discloses this confound rather than presenting them as a same-model controlled comparison.

## Final submission artifacts

- `POLARIS_ASSIGNMENT.md`: complete write-up grounded in the committed trace JSON files.
- `Loka_Surya_Prakash_Pentakota_Polaris_Aviation_RAG_Assignment.pdf`: PDF export of the write-up.
- `traces/`: the three actual OpenRouter trace outputs.
