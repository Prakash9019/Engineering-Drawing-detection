# System design

## Current architecture

This is a local, single-host P&ID extraction demo. The Next.js page uploads a drawing and optional workbooks to FastAPI. FastAPI validates extensions and file signatures, writes files to a per-job directory, stores a job and durable events in SQLite, then returns a job ID. A separate Python worker claims jobs from the SQLite queue with a renewable lease and invokes the existing extraction scripts through LangGraph. Job events are available through replayable server-sent events (SSE), and the UI falls back to polling status when needed. Completed workbooks, reports, JSON, hierarchy views, and allowlisted visual overlays remain in the job directory.

```mermaid
flowchart LR
  U[Next.js browser] -->|multipart upload / status / SSE| A[FastAPI]
  A --> F[(Local job files)]
  A --> Q[(SQLite queue and events)]
  W[Worker] --> Q
  W --> G[LangGraph + SQLite checkpoints]
  G --> S[12 logical extraction stages]
  S --> M[Gemini API]
  S --> O[OCR, OpenCV, Excel and JSON artifacts]
  O --> F
  A -->|allowlisted downloads| U
```

## Processing graph and stage roles

The UI presents 12 logical stages. The existing scripts are grouped into graph nodes and stage events:

1. Format inspection and image preparation (`step1_format_detect.py`).
2. Title block and revision metadata (`step2_title_block.py`).
3. Revision cloud detection (`step2b_cloud_detection.py`).
4. Notes extraction (`step3_notes_agent.py`).
5. SOW symbol memory (`step4_sow_agent.py`).
6. Tables and schedules (`step6_table_agent.py`).
7. Full-sheet candidate extraction (`step5a_candidate_extraction.py`, forced full drawing).
8. Full-sheet geometric association (`step5b_geometric_association.py`).
9. Full-sheet hierarchy and hierarchy views (`step5b2_hierarchy.py`, `step9_hierarchy_deliverables.py`).
10. Register/notes validation and duplicate resolution (`step5c_validation_engine.py`, `step5d_duplicate_resolution.py`).
11. CEDM normalization (`step7_cedm_normalizer.py`).
12. Confidence routing and deliverables (`step8_confidence_router.py`, coverage/comparison reports and stage visualization).

The worker intentionally uses two graph legs. The pre-review leg runs format/title and Step 2B cloud detection, then releases its lease with `awaiting_cloud_review`. FastAPI serves the existing Step 2C editor from that job's artifacts. Saving approved geometry writes `approved_clouds.json`, `cloud_mask_approved.png`, and `overlay_approved.jpg`, changes the persisted phase to `post_cloud_review`, and requeues the same job. The second graph leg resumes with notes and the remaining stages. This is a practical durable human checkpoint without keeping a worker process idle or pretending that an asynchronous browser editor is a synchronous LangGraph node.

After notes, scope, and table stages, the graph extracts full-sheet candidates. It fans out: the hierarchy branch always uses full-sheet candidates; the deliverable branch checks `extraction_scope` in `drawing_context.json`, running a cloud-scoped extraction for `CLOUD_ONLY` or reusing full-sheet results otherwise. The branches rejoin before validation, deduplication and normalization. The final visualizer creates annotated detection and deduplication images; the UI shows the approved-cloud overlay and final deduplicated overview. Six paired eval gates check artifact and data contracts; they do not judge semantic accuracy or replace a labelled recall benchmark.

## Why these components

- **Gemini** handles image understanding and structured text extraction where vision is useful. OCR, OpenCV, workbook parsing, geometry, validation and output formatting remain deterministic or local where practical. `CDCI_MODEL_*` environment variables route task-specific model defaults; stage events record the selected route.
- **LangGraph** represents the explicit stage dependencies, conditional scope branch, shared workflow state and checkpointing. This bounded workflow does not use an open-ended autonomous agent loop.
- **FastAPI + Next.js** provide a small upload/status/result interface with useful separation between request handling and long-running processing.
- **SQLite + local files** make the demo self-contained and restart-friendly on one machine. SQLite `BEGIN IMMEDIATE`, leases, fencing tokens, idempotency keys, and atomic status/event updates protect basic queue operations. SQLite is not a distributed queue.
- **Observability** currently includes durable job/stage events, JSONL event files, stage stdout/stderr logs, queue metrics and a SQLite Gemini usage ledger with optional MongoDB mirroring. The code has optional Langfuse and OTLP hooks, but stages run as subprocesses and the worker's in-process Gemini instrumentation does not automatically cross that process boundary. `observation()` is not wired around the graph stages. Therefore do not describe the current application as having verified end-to-end distributed traces. Langfuse/OTLP require their packages, credentials/endpoints and an external service; none is required for the local demo.

## Routing, retries, state and errors

The worker passes `GEMINI_KEY` (or supported Google/Gemini aliases) into child stage processes and normalizes provider environment names. Keys are not placed in graph state, queue payloads, browser code, or stage command arguments. The UI does not send an API key. Local shared-key auth exists on the API for non-browser clients, but the local browser demo expects auth disabled; a deployed authenticated UI needs a server-side session/BFF.

Each stage runs in a subprocess with a two-hour outer timeout. New Google GenAI clients use one SDK attempt and a configurable 120-second HTTP timeout (`CDCI_GEMINI_TIMEOUT_MS`); the stage runner retries once for timeouts or recognized transient provider errors, and the worker has bounded whole-job retries with a renewable queue lease. LangGraph checkpoints use the job ID as thread ID. Stage failures are recorded in the job message and worker logs; the UI displays the job failure. Token counts and estimated cost are recorded only when usage metadata is captured, and cost is unknown unless rates are configured. The existing usage hooks are not a complete per-stage ledger for this subprocess architecture.

Artifacts are written to each job's private local workspace. The API exposes only named allowlisted outputs after completion; it checks the resolved file remains directly inside that workspace. Uploads have size limits, extension/signature validation, and optional ClamAV scanning. API health is a liveness check, not a Gemini, worker, MongoDB, or tracing readiness check.

## Scale-up path and trade-offs

For multiple hosts/users, retain the explicit graph and stage contracts but move job/checkpoint state to PostgreSQL, queue work with Redis/SQS, store large inputs and outputs in object storage, and run isolated workers with concurrency/rate limits for Gemini. Add OIDC-backed sessions, tenant ownership checks on every job and artifact operation, signed downloads, secret management, retention policies, backup/recovery, dead-letter handling and distributed quotas. Propagate OpenTelemetry context across worker and subprocess boundaries, instrument provider calls at the point they occur, and verify exports against real OTLP/Langfuse services before claiming tracing. Add labelled drawing benchmarks to measure recall and critical misses.

The current design favors a low-cost demo that a recruiter can run locally. Its limits are single-host SQLite, local disk, one worker process by default, optional rather than verified external observability, model availability/quota dependence, OCR executable setup, and no production identity/tenant boundary. Explain the scale-up items as future work; they are not implemented features.
