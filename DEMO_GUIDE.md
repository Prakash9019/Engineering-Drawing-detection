# Local demo guide

## Requirements

- Windows 10/11, Python 3.10+, Node.js 20+, npm and Git.
- A valid Gemini API key. Keep it in the root `.env`; never place it in a `NEXT_PUBLIC_*` variable.
- Tesseract OCR installed and on `PATH` for full OCR quality. `pytesseract` is only the Python wrapper. PDF input is supported; `pdftoppm` improves rasterization but the pipeline has a fallback.
- Optional: Langfuse credentials, an OTLP trace endpoint, MongoDB Atlas, and ClamAV. They are not needed for the local demo. MongoDB is an optional mirror, not the queue.

For optional integrations, the environment names are in `.env.example`: `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL`; `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT`; `MONGODB_URI` and `MONGODB_DATABASE`; and `CDCI_CLAMAV_MODE`/`CDCI_CLAMAV_BINARY`. The Langfuse and OTLP Python packages are optional and are not installed by the base requirements: install `langfuse` and `opentelemetry-sdk opentelemetry-exporter-otlp-proto-http` only when enabling those hooks. These hooks have not been verified against external services in this checkout.

## Setup (PowerShell)

From the repository root:

```powershell
py -3.10 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env
```

Set `GEMINI_KEY` to a valid key. Keep `CDCI_AUTH_REQUIRED=false` for this local UI (default); the browser intentionally sends no API key. Keep `.env` private. The task model defaults are listed in `.env.example` and can be changed with `CDCI_MODEL_*` settings. Do not set `NEXT_PUBLIC_CDCI_API_KEY`.

If you already have an older `.env`, update its `CDCI_MODEL_*` values to match `.env.example`; existing 2.5 model IDs may be unavailable to new API users. Current defaults use Gemini 3.5 Flash-Lite for classification and text tasks, Gemini 3.8 Flash as the table fallback, and Gemini 3.1 Pro Preview for dense drawing understanding. Gemini HTTP calls time out after `CDCI_GEMINI_TIMEOUT_MS` (120 seconds by default).

Install Tesseract OCR (one option, in an elevated PowerShell if required by machine policy):

```powershell
winget install --id UB-Mannheim.TesseractOCR -e
```

Close and reopen terminals after installation, then confirm `tesseract --version` works. If `winget` is unavailable, install the Windows Tesseract distribution and add its install folder to `PATH`.

## Start the services

Open three PowerShell terminals in the repository. Activate the virtual environment in both Python terminals.

Terminal 1, API:

```powershell
.\.venv\Scripts\Activate.ps1
python -m uvicorn api.app:app --host 127.0.0.1 --port 8000
```

Terminal 2, worker:

```powershell
.\.venv\Scripts\Activate.ps1
python -m api.worker
```

Terminal 3, frontend:

```powershell
cd web
npm install
$env:NEXT_PUBLIC_API_URL = "http://127.0.0.1:8000"
npm run dev
```

Open [http://localhost:3000](http://localhost:3000). The API health check is [http://127.0.0.1:8000/api/health](http://127.0.0.1:8000/api/health). Keep the API and worker environments consistent: both load the root `.env` at startup.

## Submit and review a drawing

Choose a PDF, PNG, JPG/JPEG, or TIFF drawing in the upload panel. `input_drawing.jpg` is the checked-in sample. The default Annexure-4 and Annexure-2/SOW workbooks are used when you do not upload replacements. Keep SAHI workers at `1` for a first run. Select **Queue extraction workflow**.

The dashboard shows the job ID, current status, stage events, six deterministic paired quality gates, extraction scope, and errors. After revision-cloud detection it deliberately pauses at **Step 2C**. Open the embedded or full-size cloud editor, correct the green cloud boundaries if needed, then choose **Done → Save & Exit**. That writes `approved_clouds.json`, `cloud_mask_approved.png`, and `overlay_approved.jpg`, and automatically requeues the same job for the remaining stages.

On completion, the results panel displays the approved cloud overlay and final deduplicated tag overlay (`stages/dup_filtered_overview.jpg`) before offering downloads. Download `final_tags.xlsx`, `final_hierarchy.xlsx`, the hierarchy HTML views, coverage report, comparison workbook, and (if routing produced items) `human_review_queue.json`. A review queue is an output for exceptional tags; it does not create an empty approval gate. Files are stored under `runtime/jobs/<job-id>/`; SQLite queue and checkpoint files are under `runtime/`.

## Troubleshooting

- **Upload says Gemini key is missing:** set `GEMINI_KEY` in root `.env`, then restart both API and worker. The key is checked at enqueue time and used by the worker.
- **401 or 503 from the API:** local UI use requires `CDCI_AUTH_REQUIRED=false` and `CDCI_AUTH_MODE=local`; restart the API after changing `.env`. Do not work around this by putting a key in frontend code.
- **Queued job never starts:** confirm `python -m api.worker` is running and its terminal has no startup error. Both processes must use the same root `.env` and runtime directory.
- **UI cannot reach the API:** confirm the health URL works and `NEXT_PUBLIC_API_URL` is `http://127.0.0.1:8000`; restart Next.js after changing it.
- **Tesseract warnings / weak OCR:** install Tesseract and ensure `tesseract --version` works in the worker terminal. OCR helper failures are caught, but results can be poorer without it.
- **Job failed:** read the job message in the UI and `runtime/jobs/<job-id>/logs/pipeline.log`. Retryable provider errors are retried once by the stage runner; the queue retries the job up to `CDCI_JOB_MAX_ATTEMPTS`.
- **Gemini quota/model error:** verify key access, quota, network, and that configured model names are enabled for the account. The configured default model IDs can change availability over time.
- **Gemini 503 / high demand:** the graph makes bounded retries; a retry can still fail during a provider outage. Check the stage log and try again later. The dashboard reports failed status rather than claiming completion.
- **No external traces:** tracing export requires installed instrumentation packages plus a reachable OTLP endpoint; Langfuse requires its SDK and valid project keys. The local event history and JSON logs are not distributed traces.

## Recruiter walkthrough (5–7 minutes)

1. **0:00–1:00 — Start and orient.** Show the three terminals, health endpoint, and dashboard. Explain the API/worker split and local SQLite queue.
2. **1:00–2:00 — Submit.** Upload `input_drawing.jpg`, keep the default workbooks and one patch worker, and enqueue it. Point out the generated job ID.
3. **2:00–3:00 — Review a real intermediate artifact.** When Step 2C appears, open the cloud editor, point out the source drawing and editable cloud geometry, make a small correction if appropriate, then save. Explain that the same queued job resumes from its durable job directory.
4. **3:00–5:30 — Follow progress.** Show stage-by-stage updates and paired gates while the worker runs. Explain the full-sheet hierarchy branch and scope-based deliverable branch.
5. **5:30–7:00 — Inspect output.** Show the approved-cloud and final-tag images first, then download `final_tags.xlsx` or `final_hierarchy.xlsx`. Explain that a tag review queue is optional and only contains routed exceptions.

Gemini is an external service, so processing duration and model output vary. A live run was only verified when the accompanying check report says so.

## Verification performed in this checkout

As of 2026-11-29, `tests/test_core.py`, `tests/test_evals.py`, and `tests/test_durable_queue.py` passed, including the durable pause/resume test for Step 2C. The focused API tests passed for saving cloud approval and serving nested final overlays; frontend typecheck passed. A production frontend build compiled successfully, but its final static-page collection did not complete in the command time window. A real upload was accepted, and the Gemini 3.5 Flash-Lite classification and title/revision requests returned HTTP 200 after updating the model IDs and using the Windows trust store. The end-to-end run did not complete: Gemini returned transient 503 responses during title processing in earlier attempts, and the latest run remained in revision-cloud processing until stopped. Tesseract was not installed, so those live runs used the pipeline's OCR fallback. A completed external Gemini processing run, completed workbook/artifact download, and external Langfuse/OTLP trace delivery were not verified.
