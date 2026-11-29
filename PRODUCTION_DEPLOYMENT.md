# Deployment profiles and scale-out acceptance gates

## Local container profile
`docker compose up --build` starts the API, one worker and Next.js. It uses a shared local volume and SQLite. This is a reproducible demo container profile, not multi-host or multi-worker production.

## Real scalable production profile
Do not set a replica count above one for this SQLite worker profile. To meet the 500-upload objective, the following adapters/services must be provided:
- PostgreSQL for jobs, tenant/ownership metadata and LangGraph checkpoints.
- Redis Streams/Celery or SQS for at-least-once queue delivery, visibility timeouts and dead-letter queue.
- S3-compatible object storage for drawings and artefacts; private buckets, KMS encryption, lifecycle and presigned URLs.
- OIDC/BFF that validates issuer, audience, signature, nonce/state and maps subject to tenant; secure HttpOnly cookies, CSRF and per-object authorization.
- Distributed Gemini quota controller/token bucket. Worker concurrency should be centrally budgeted by model and project quota, not a local semaphore.
- OpenTelemetry SDK/exporter, metrics backend, alert policies, logs redaction and correlation IDs.
- Malware scanner service or ClamAV daemon with signature updates.

## Capacity planning
500 uploads is a queueing workload, not a promise that 500 GPU/model tasks execute at once. Limit ingress size/count, enqueue each item, scale workers based on queue age/depth, and cap concurrent Gemini requests to the account quota. Provision object storage and worker scratch disks independently.

## Rollout
1. Deploy adapters and migrations to staging.
2. Run contract/integration tests against staging PostgreSQL, Redis/SQS emulator and object store.
3. Test duplicate submissions, worker kill/lease expiry, redelivery, DLQ replay, object-store outage and DB failover.
4. Test OIDC tenant A/B cross-access for list/get/SSE/download/review.
5. Load-test 500 simultaneous upload requests with realistic document sizes; measure API p95, queue wait p95, worker throughput, errors, provider 429 and cost.
6. Enable canary; observe; then increase traffic.

## Required operator inputs
Production cloud account, OIDC issuer/client, secret references, DNS/TLS, database/broker/object-store endpoints, Gemini quota limits, retention policy and the licensed drawing dataset. No production credentials should be committed to this repository.
