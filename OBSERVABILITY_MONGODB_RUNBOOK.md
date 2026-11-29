# CDCI Observability, Gemini Usage & MongoDB Runbook

## Services

- **OpenTelemetry (OTel):** standard APIs for traces/spans; it is not a dashboard.
- **Langfuse:** hosted trace UI. Python SDK v5 is OpenTelemetry-based and supports Langfuse Cloud v4. Docs: https://langfuse.com/docs/observability/sdk/overview
- **MongoDB Atlas Free:** 0.5 GB hard storage cap, 100 ops/sec and 500 connections. Suitable for small metadata/usage records, not raw drawings or a 500-worker queue. Limits: https://www.mongodb.com/docs/atlas/reference/free-shared-limitations/

## 1. Langfuse setup

1. Create a project at https://cloud.langfuse.com.
2. Create project public/secret API keys.
3. Set the project region base URL in `.env`.

```dotenv
LANGFUSE_PUBLIC_KEY=pk-lf-...
LANGFUSE_SECRET_KEY=sk-lf-...
LANGFUSE_BASE_URL=https://cloud.langfuse.com
CDCI_TELEMETRY_ENABLED=true
```
Never use NEXT_PUBLIC_ for the secret; API and worker read the server-side `.env`.

## 2. OpenTelemetry

Langfuse SDK is recommended and internally uses OTel. Direct OTLP exporters are only needed to send generic traces to another collector. See https://langfuse.com/docs/integrations/native/opentelemetry for endpoint and auth for your project region.

## 3. MongoDB Atlas Free

1. Create a free shared cluster at https://www.mongodb.com/products/platform/atlas-database
2. Create a database user; add your current IP to Network Access.
3. Choose Connect > Drivers > Python and copy the SRV URI.
4. Configure:

```dotenv
MONGODB_URI=mongodb+srv://<user>:<url-encoded-password>@<cluster-host>/?retryWrites=true&w=majority
MONGODB_DATABASE=cdci
CDCI_MONGODB_TIMEOUT_MS=5000
```
MongoDB receives usage entries; metadata mirror adapter is provided. The current queue and LangGraph checkpoint remain SQLite, and drawing/result files stay local under runtime/jobs. This avoids exhausting Atlas Free. 0.5 GB is a hard cap with no auto-expand.

## 4. Gemini tokens and cost

The recorder persists provider-reported prompt/input, candidate/output, thought, cached and total tokens. Cost stays null until all four USD-per-million rates are configured. Use exact rates for each selected model and modality from your current billing schedule; do not treat an estimate as an invoice.

```dotenv
CDCI_GEMINI_PRICE_INPUT_PER_MILLION=
CDCI_GEMINI_PRICE_OUTPUT_PER_MILLION=
CDCI_GEMINI_PRICE_THOUGHTS_PER_MILLION=
CDCI_GEMINI_PRICE_CACHED_PER_MILLION=
```
Local ledger: `runtime/usage.sqlite3`; MongoDB: `cdci.model_usage`.

## 5. Windows verification

```powershell
python -m pip install -r requirements.txt
python -m pip check
python -m pytest -q tests/test_telemetry_usage.py tests/test_mongodb_optional.py
# Terminal 1
python -m uvicorn api.app:app --host 127.0.0.1 --port 8000
# Terminal 2
python -m api.worker
# Terminal 3
cd web
$env:NEXT_PUBLIC_API_URL = "http://127.0.0.1:8000"
npm run dev
# Terminal 4
python -c "from api.telemetry import configure_telemetry; configure_telemetry(); print('telemetry initialized')"
python -c "from api.mongodb import MongoJobMetadata; m=MongoJobMetadata(); print('Atlas ping:',m.ping()); m.close()"
```
Submit a real drawing at http://localhost:3000 and wait for Gemini calls. Check Langfuse traces and Atlas Data Explorer collection `cdci.model_usage`. If Mongo is unset, inspect `runtime/usage.sqlite3`.

## 6. Honest limitations

The usage recorder is implemented and tested against mocked provider usage metadata. The actual stage call sites still need wiring so each GenAI response passes `response.usage_metadata` to `record_gemini_usage`. MongoDB is an optional metadata/usage destination, not a distributed lease queue or checkpoint store. The current worker/queue remains single-host SQLite. Full 500-job multi-host operation needs an atomic broker, shared checkpoints, shared artefact storage, auth, and load/failure tests.
