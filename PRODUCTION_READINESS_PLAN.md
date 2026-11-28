# CDCI Production Readiness Plan

This document tracks implementation separately from validation. Do not mark a gate complete merely because its interface or configuration exists.

## Current architecture boundary
The merged implementation is a local, single-host demo: FastAPI + SQLite job/event store + SQLite LangGraph checkpointer + a separate worker process + Next.js UI. It is not a horizontally scalable production deployment.

## Hardening work in this iteration
- [ ] Worker lease cancellation and fencing: stop launching further side effects after lease loss; conditional finish must verify current owner and lease generation; stale workers must not write terminal state/events.
- [ ] Queue observability: enqueue/claim timestamps, queue wait seconds, oldest queued age, running/expired lease counts, retries, and worker heartbeat age. Metrics must be bounded-cardinality and Prometheus scrape friendly.
- [ ] Upload validation: enforce allowed extensions AND file signatures/container structure; reject malformed PDFs/images/spreadsheets, archive bombs, unexpected MIME, and empty files. Make malware scanner integration fail closed when enabled; document local scanner-unavailable mode as non-production.
- [ ] Identity boundary: make local development auth explicit; require an OIDC/BFF integration for non-local deployments; never accept browser-exposed privileged secrets. Every job operation must check tenant/user ownership.
- [ ] Scalable storage contract: define repository interfaces for jobs/checkpoints/artifacts and production adapters for PostgreSQL + Redis/SQS + S3-compatible object storage. Do not describe SQLite as multi-worker or multi-host.
- [ ] Accuracy benchmark: add a versioned annotation schema, benchmark manifest, matcher, per-drawing and aggregate precision/recall/F1, missed/extra tags, stage timing, and report generation. No synthetic scores. A labelled corpus and reviewer-approved annotations are external prerequisites.

## External prerequisites (cannot be fabricated)
- OIDC issuer/client ID, redirect URI, secret management and production domain.
- PostgreSQL, Redis or SQS, object storage, malware scanning service, tracing backend.
- At least a representative labelled drawing corpus with ground-truth tags, IDs, locations, hierarchy and scope annotations, plus licence/permission to process it.

## Acceptance gates
1. Lease-loss test proves stale worker cannot finish or emit success and the active worker can reclaim.
2. Queue metrics test covers empty/queued/running/expired/completed workloads and valid Prometheus exposition.
3. Upload tests cover valid PDF/raster/XLSX plus spoofed extension, malformed header, oversized file, invalid archive and disallowed type.
4. Auth tests prove local-only bypass cannot run in production; user A cannot read/download/review user B's job.
5. Adapter contract tests run against test PostgreSQL/Redis/object storage in CI before calling the production adapters complete.
6. Accuracy tests run only on held-out, labelled drawings; report counts and per-drawing metrics with a documented matching tolerance.

## Validation policy
After implementation gates pass, run Windows and Ubuntu unit/integration CI, frontend typecheck/build, service-adapter integration tests, and finally a full real-drawing/Gemini end-to-end test. Until then, do not claim production readiness or extraction accuracy.
