# Polaris Aviation assignment package

An isolated, reproducible BM25 + OpenRouter retrieval experiment. The existing production P&ID workflow remains unchanged; its bounded Excel/JSON path uses deterministic lookups rather than vector RAG.

## Components

- `rag_trace.py`: paragraph chunking, full BM25 ranking (including zero-score chunks), top-k context selection, optional governing-notes pinning, OpenRouter chat-completion generation, JSON trace output, and offline self-test.
- `test_rag_trace.py`: three offline pytest cases for the good query, baseline miss, and pinned-notes experiment.
- `corpus/`: an engineering tag-rule excerpt and explicitly recreated sample drawing notes / valve reference.
- `ASSIGNMENT_DRAFT.md`: write-up skeleton. Do not submit until replaced with actual model traces and verified personal ownership.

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
python polaris_assignment/rag_trace.py --query "Which tag formats and loop number lengths are supported for FIT instrument tags?" --top-k 3 --out polaris_assignment/traces/good.json
python polaris_assignment/rag_trace.py --query "What is the normalized tag number for BV-02206?" --top-k 1 --out polaris_assignment/traces/weak_baseline.json
python polaris_assignment/rag_trace.py --query "What is the normalized tag number for BV-02206?" --top-k 1 --pin-notes --out polaris_assignment/traces/weak_experiment.json
```

Every trace stores the exact retrieved context, its pinned status, the full ranked list (including zero-overlap chunks), the model answer, and a recreated-data notice. The traces require a valid OpenRouter key and must be generated from real runs; do not fabricate or hand-author them.

## Important limitations

This experiment uses lexical BM25, not embeddings or a vector database. `--pin-notes` is a controlled retrieval experiment that pins the sample General Notes file; a production implementation should scope governing notes by drawing ID, revision, permissions, and document type rather than globally pinning every note.

The sample Unit 129C rule and BV-02206 tag are recreated examples, not production/client evidence.


## OpenRouter configuration

The runner sends a standard chat-completions request to `https://openrouter.ai/api/v1/chat/completions` using Python's standard library. Set `OPENROUTER_API_KEY` locally; never put the key in source control. The default model is `openrouter/free`. You can override it with `OPENROUTER_MODEL` or `--model provider/model-slug`. Free model availability and rate limits can vary. No additional OpenRouter SDK is required.
