# Final Roadmap Gap Assessment (2026-11-29)

This is the implementation status, not a claim that production deployment or measured model quality has been achieved.

## Merged baseline
PRs #1, #2 and #3 are merged to `main`. Latest verified merge commit before this branch: `313d944368ec9613cbef81d6d689fa6db472bf5b`. GitHub Actions run #108 for that commit completed successfully. See [run #108](https://github.com/Prakash9019/Engineering-Drawing-detection/actions/runs/46176953879).

## Code deliverables in this final PR
- Local one-command PowerShell runner with per-stage output checks, retry-once, and opt-in file-existence resume.
- Bounded batch upload endpoint; each drawing is submitted as an independent durable job.
- Storage/job repository and artifact-store protocols with local SQLite/filesystem adapters.
- Dockerfiles and a local Docker Compose profile (API + one worker + web).
- Benchmark schema v2: per-drawing and aggregate tag TP/FP/FN, precision/recall/F1, optional stage-level tag slices, and OCR character error rate.
- CI parses the PowerShell runbook syntax on Windows.
- Ownership / upload / queue / lease / eval tests retained and extended.

## Important caveats discovered in the source
- Resume mode in `run_pipeline.ps1` skips a stage when its required output files already exist. It does not fingerprint inputs, model versions, prompts or upstream artifacts. Delete stale outputs or use `-Force` when inputs/configuration change. This is a simple local resume helper, not a transactional stage checkpoint engine.
- The Docker Compose profile mounts SQLite on one shared local volume and runs one worker. Do not scale this compose profile horizontally.
- The batch API enqueues separate jobs sequentially, not atomically as one batch. If an upload fails halfway through, already-enqueued earlier jobs remain queued. Client must track returned job IDs.
- Repository protocols establish adapter seams only. PostgreSQL, Redis/SQS and S3 adapters are not implemented by this PR.
- The UI's current authentication flow is a local demo key. A genuine OIDC BFF and verified tenant claims are still needed before public multi-user deployment.
- Gemini token/cost telemetry is not fabricated. Provider usage metadata must be captured from the actual model clients and priced against the contracted model rates.

## External acceptance gates (cannot be truthfully completed by code generation alone)
1. **OIDC:** configure issuer, audience/client, redirect/callback, secure BFF session, CSRF and tenant mapping; add integration tests with a real provider or trusted local OIDC test server.
2. **Scale-out:** implement and deploy PostgreSQL job + LangGraph checkpoint adapters, Redis/SQS consumer/visibility timeout/DLQ, private S3 objects/signed URLs, distributed Gemini token bucket, autoscaling, and failure recovery tests.
3. **Security operations:** provision malware scanner and signature updates; secret manager; encryption; audit retention; backup/restore and incident procedures.
4. **Quality:** supply at least three representative drawings as the original plan requires, each with reviewer-approved Annexure-4 tag truth plus notes/title text and preferably tag boxes/hierarchy/scope truth. Hold out drawings by project, then run the pipeline and evaluator. Report precision/recall/F1, CER, misses/extras and per-stage metrics. The 90% precision, 95% recall and 98% OCR targets are acceptance goals only, not currently measured.
5. **Pipeline fixes based on data:** empty tag-text OCR reconciliation, registry matching edge cases, description normalization and confidence-weight tuning must be based on observed false positives/negatives. No thresholds are changed blindly.
6. **Load test:** submit 500 realistic uploads, track API p95, queue wait p95, throughput, model 429 rate, retry rate, worker memory/disk and cost. The local SQLite profile is not valid for this test.

## Orchestration decision
The original implementation plan proposes Agno autonomous agents. The later `SYSTEM_DESIGN.md` explicitly recommends LangGraph for this finite, branching, deterministic extraction DAG. This repository retains LangGraph and existing extraction scripts rather than introducing an additional autonomous-agent layer that could make stage execution less predictable.

## How to validate
1. Use the repo's Windows + Ubuntu CI and frontend jobs.
2. Run the PowerShell script on actual Windows with Tesseract, Poppler and a Gemini key.
3. Run a real drawing through the web API/worker and inspect all artifacts.
4. Build a labelled manifest and run `tools/evaluate_dataset.py`.
5. Run staging service integration and 500-upload load test only after production adapters exist.


## Latest final-PR validation snapshot
PR #4 latest commit at time of this note: `d771c3e4c11ac2fcb24981142843544fcd05695c`.
- GitHub Actions run #152: Ubuntu dependency install, compile and full Python tests passed; frontend install, typecheck and Next.js build passed.
- Windows job was still in dependency installation when this snapshot was recorded. Windows compile, pytest and PowerShell parser are therefore pending; do not treat the run as fully green.
