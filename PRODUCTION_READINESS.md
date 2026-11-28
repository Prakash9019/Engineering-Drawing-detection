# CDCI Production Readiness and Hardening

## Current state
The application is a local single-host deployment: FastAPI, SQLite queue/event store, SQLite LangGraph checkpointer, one worker process, and a Next.js UI. It is not yet a multi-host production service.

## Implemented in this branch
- Monotonic lease fencing token; completion/failure writes require the current token.
- Lease guard heartbeats and stale-worker abandonment after lease loss.
- Per-job owner field and authorization checks on read, SSE, download, review, and list operations.
- Content validation for PDF/image/workbook uploads, in addition to extension and byte limits.
- Optional ClamAV scan. `CDCI_CLAMAV_MODE=required` fails closed if scanner is unavailable or rejects the file.
- Queue depth, oldest queued age, accumulated wait, running job count, expired leases, and heartbeat-age Prometheus gauges.
- Local-demo API key auth is rejected outside development/test/local. `CDCI_AUTH_MODE=oidc` deliberately fails closed until a real trusted OIDC BFF integration is installed.
- Benchmark harness and annotation contract added separately; actual accuracy results require licensed/reviewer-labelled examples.

## Configuration
Local demo:
```dotenv
CDCI_ENV=development
CDCI_AUTH_MODE=local
CDCI_API_KEY=
CDCI_AUTH_REQUIRED=false
CDCI_CLAMAV_MODE=disabled
```
Private local scanning:
```dotenv
CDCI_CLAMAV_MODE=required
CDCI_CLAMAV_BINARY=clamscan
```
Production must not use the local API-key mechanism or the SQLite storage adapter. Configure an OIDC BFF and trusted identity middleware, then use a production storage/queue deployment.

## Remaining production infrastructure
1. OIDC issuer/client, callback URL, session-cookie policy, CSRF protections, identity-to-tenant mapping and trusted BFF middleware.
2. PostgreSQL job store and PostgreSQL LangGraph checkpointer; Redis/SQS queue or equivalent durable broker.
3. Object storage with encryption, lifecycle policies, private buckets, retention and signed downloads.
4. Distributed Gemini quota/rate limiting, dead-letter handling, worker autoscaling and backpressure.
5. ClamAV or managed malware scanning service, patching and incident process.
6. OpenTelemetry traces, metrics backend, alerting, backups and disaster-recovery drills.
7. A representative annotated drawing dataset with permission to use it, held-out split, and domain-reviewed tag/box/hierarchy ground truth.

## Accuracy benchmark
The benchmark runner consumes JSONL annotations. Each line is one drawing:
```json
{"drawing_id":"drawing-001","ground_truth_tags":["PIT-101","XV-201"],"predicted_tags":["PIT-101","XV-202"]}
```
Use normalized, case-insensitive exact tag matching first. Report TP/FP/FN, precision, recall and F1 for each drawing and globally. Do not interpret this simple tag-level matching as spatial or hierarchy accuracy; those require their own annotations and evaluators. Keep benchmark files and data licensing details outside the public repository unless the drawings are cleared for publication.

Run:
```powershell
python tools/evaluate_dataset.py --annotations path\to\annotations.jsonl --output benchmark-report.json
```

## Acceptance gates before end-to-end test
- Lease fencing tests prove stale owners cannot complete, fail, or emit terminal success.
- Upload tests reject spoofed and malformed content and exercise optional malware scanning.
- Ownership tests prove cross-principal reads/reviews/downloads are denied.
- Queue metric tests cover empty, queued, running and expired-lease conditions.
- Postgres/queue/object-store contract tests execute against disposable service instances in CI.
- Accuracy report uses a documented, reviewer-approved, held-out dataset; no invented metrics.
- Full Windows/Ubuntu CI, frontend typecheck/build, and real drawing/Gemini run pass.
