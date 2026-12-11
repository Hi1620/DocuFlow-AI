# Backend Stability Investigation Report

## Status

Stability safeguards are implemented and the automated suite passes. The original disconnect was not reproduced as a backend crash, so the exact trigger of every reported incident is not proven. This report does not claim permanent resolution.

## Findings and evidence

- At inspection, exactly one process owned a listening socket on API port 8000 and one on Vite port 5173. The Uvicorn worker had a `.venv` launcher parent but no second listener. Both API health routes (`:8000/api/v1/health` and the Vite proxy route `:5173/api/v1/health`) returned HTTP 200. Startup checks confirmed the protected API routes return the expected unauthenticated 401; that response is an authentication state, not a server outage.
- The existing Uvicorn process was running without `--reload`; Vite was using `--strictPort`. Both startup scripts reported and reused the healthy existing services. No process was stopped or restarted.
- The React dashboard loaded in Brave and showed `Connected`; the existing review page also loaded. An initial blank browser frame settled to the application, so that transient frame alone is not evidence of an API crash.
- A confirmed timeout mismatch could create a false disconnect during database contention: the React request timeout was 8 seconds while SQLite waits up to 15 seconds (`busy_timeout=15000`). The ordinary request timeout is now 20 seconds. The API and proxy answered the health checks in approximately 0.1 seconds during the initial probe.
- Sidebar and top-bar connection indicators previously had inconsistent status handling. The retryable read path now keeps stale data visible as `Reconnecting`, distinguishes session expiry, and does not clear an authenticated user after a temporary network error.
- Approximately 492 MB of 6,006 MB physical memory was free at the latest probe. `ollama ps` showed no loaded model; an earlier CPU sample ranged from 8% to 25%. This indicates low memory headroom, but does not prove memory exhaustion caused the reported disconnects.
- Windows event history contained WER BlueScreen/LiveKernelEvent entries, but no evidence linked them to the Python API. The pre-existing API log file was absent, so historical Python tracebacks could not be confirmed. New API starts now write sanitized diagnostics to `%LOCALAPPDATA%\DocuFlowAI\logs\api.log`.

**Root-cause conclusion:** The current evidence does not establish that FastAPI was crashing. The most concrete application-level contributors were the shorter-than-SQLite frontend timeout and inconsistent frontend connection reporting. System-level crash events and any specific historical outage trigger remain unconfirmed.

## Changes implemented

- Safe React Query reads retry at most twice with bounded exponential delay; HTTP 4xx responses are not retried. Uploads and other mutations retain no automatic retry.
- The shared connection indicator reports Connected, Processing document, Reconnecting, Backend unavailable, or Session expired. Processing includes queued, reading, extracting, and validating states. Health polling is less frequent when healthy and faster after errors.
- Session verification uses bounded retries and preserves the current session on temporary network errors. HTTP 401 remains an authentication event.
- Ordinary API requests now time out after 20 seconds (above SQLite's 15-second lock wait); uploads retain their existing 30-second timeout.
- Startup scripts reuse healthy DocuFlow services, verify API/proxy contracts and readiness, enforce port 5173 for Vite, and refuse incompatible port conflicts without killing processes. New API starts use the project `.venv`, avoid reload mode and rotate a local diagnostic log.
- Document AI failures now log the exception type; unexpected API and background-processing exceptions also log traceback frames. Logs omit exception messages and document content.
- Existing low-memory protections were retained: deterministic extraction runs first, document inference is serialized to one worker, provider calls are bounded, Gemini remains an optional permission-gated backup, and previews stay lazy-loaded. No model or dependency was added.
- Operational guidance was added to `docs/MAINTENANCE.md`.

At the initial investigation, the running API was left in place. A later user-authorized follow-up confirmed that PID 3564 predated source changes and used the global Python executable. After confirming no active document processing or unsaved review edits, only that DocuFlow process was stopped and the API was started through the project `.venv`; PID 25028 logged successful Uvicorn startup. The versioned health endpoint then returned HTTP 200 directly and through Vite.

## Validation

- Focused Python stability tests: **55 passed**.
- Complete Python suite using the project `.venv` and isolated test databases: **169 passed**, one Starlette/httpx deprecation warning.
- Frontend typecheck: **passed** (also run by the production build).
- Frontend lint: **passed with 0 errors and 2 existing Fast Refresh warnings** in `ThemeProvider.tsx` and `toast.tsx`.
- Frontend production build: **passed**.
- `start_api.bat` and `start_react.bat`: both reused the existing healthy services; listener checks still showed one listener on each configured port.
- Browser verification: dashboard and review page loaded from the local React application; no upload, approval, export, or other write was performed.
- Idle health monitoring: **10.1 minutes**, 20 rounds, 40 read-only API/proxy health checks, 0 failures; maximum response time 486 ms and p95 276 ms. No documents or accounts were modified.

## Stability scenario coverage and remaining limitations

| Scenario | Result |
|---|---|
| Normal startup | Healthy API/frontend reuse passed; a fresh API process was not launched alongside the live service. |
| Ten-minute idle | 10.1-minute read-only health monitor passed: 20 rounds, 40 API/proxy checks, 0 failures. |
| Dashboard navigation | Browser-loaded overview and document review pages. |
| Valid purchase-order upload | Isolated end-to-end Python workflow passed through review, approval, and export. |
| Invalid upload | Isolated processing-failure, retry, and retained-upload tests passed. |
| Multiple distinct sequential uploads | Not separately exercised. Duplicate and retry workflows passed in tests. |
| Local AI timeout | Automated timeout/retry tests passed. |
| Ollama unavailable | Automated connection-failure tests passed. |
| Low-memory failure | Mocked memory-error/retry tests passed; real memory pressure was not induced. |
| Backend stop/restart | The identified stale process was restarted after user approval; the replacement's health endpoint returned 200. |
| Frontend reconnection | Bounded retry and state classification were built; after the restart, the retained review tab still displayed Reconnecting, so browser recovery is not confirmed. |
| Session expiration | Isolated API expiry/revocation test passed; the live authenticated browser state was not re-established. |
| Database locking | No live lock was induced; SQLite's configured 15-second wait was inspected. |
| Existing port conflict | Not injected; scripts were verified on the healthy-service reuse path. |
| Human approval after reconnection | Approval and organization-isolation workflows passed in isolated tests; reconnection was not induced. |
| Excel export after reconnection | Export authorization/gating passed in isolated tests; reconnection was not induced. |

The following live fault-injection scenarios were intentionally not performed against the application: multiple distinct sequential uploads, forcing a port conflict, creating real low-memory pressure, inducing a database lock, or disrupting a logged-in browser session. They could affect the active service or user state. The authorized stale-backend restart was the only live restart; no second API was launched alongside it.

## Follow-up: Reconnecting indicator

- The running OpenAPI schema contains `GET /api/v1/system/status`, `GET /api/v1/auth/me`, and `GET /api/v1/health`. Direct and Vite-proxied `/api/v1/health` requests returned HTTP 200.
- Unauthenticated direct and proxied requests to `/api/v1/system/status` and `/api/v1/auth/me` returned HTTP 401, as protected routes should. These checks do not prove an authenticated browser session works.
- A request to unprefixed `/health` returned 404, but this is not the application route: the backend and startup script use `/api/v1/health`. No repeated frontend 404 URL or body was captured, so the reported 404 remains unconfirmed.
- The retained review tab displayed Reconnecting after the restart. A separate tab displayed the sign-in page; no known fictional-account password matched the repository's test credential, and no credentials were reset or accounts created. Thus authenticated browser verification, dashboard navigation, approval availability, and five-minute browser monitoring remain incomplete.
- The status hook now retries transient read failures at most twice with bounded exponential delay, backs off polling, and stops polling on permanent HTTP 4xx errors. The indicator distinguishes 401 as Session expired, route-related 404/405/501 as API endpoint unavailable, and repeated failures as Backend unavailable. AI-provider health remains separate from backend connectivity.
- Follow-up validation: Python suite **177 passed** (one upstream Starlette/httpx deprecation warning); frontend typecheck and production build passed; lint had **0 errors and 2 pre-existing Fast Refresh warnings**. These checks do not substitute for the unfinished authenticated browser verification.

## Follow-up: protected status latency and health separation (2026-12-11)

- Pre-separation read-only operation baseline (milliseconds, three runs): complete `get_system_status()` **49.6 / 35.3 / 39.0**; `get_metrics()` **8.8 / 5.9 / 4.2**; Ollama tags **92.4 / 18.5 / 24.9**; Ollama loaded-model check **15.1 / 27.6 / 2.9**; memory check **0.5 / 0.1 / 0.1**; inference-lock check **1.5 / 0.6 / 0.7**; processing counts **0.0**. These were local operation timings, not authenticated HTTP timings.
- After the health split, three authenticated FastAPI `TestClient` requests using an isolated temporary database and fictional manager dependency returned HTTP 200 in **66.6 / 59.6 / 38.1 ms**; database availability was true and Ollama connected. This is an in-process test measurement, not a live-server or browser measurement.
- No internal operation reproduced the earlier 20-second status timeout. The available evidence does **not** identify the historical timeout's exact cause; it remains unconfirmed. The authenticated `/api/v1/system/status` browser request could not be timed: shared-page CDP connections timed out after 30 seconds, and VS Code UI navigation was interrupted by active user input. The requested five-minute page/network monitor and dashboard-to-queue-to-review navigation therefore remain incomplete.
- The frontend connection indicator now polls `/api/v1/health`, a separate public read-only SQLite `SELECT` with a one-second connect timeout. It validates the existing `documents` schema without creating a database or querying Ollama. Detailed authenticated system status remains separate and polls less often; AI/provider errors appear as AI status and do not imply FastAPI disconnection.
- Added regression checks for the read-only/non-creating probe, availability during a SQLite write transaction, and no AI-provider calls from `/health`.
- Latest validation: focused checks **3 passed**; complete Python suite **180 passed** (one upstream Starlette/httpx deprecation warning); frontend typecheck and production build passed; lint **0 errors, 2 existing Fast Refresh warnings**.
- Browser verification remains pending; do not treat these tests or local function timings as proof that the authenticated page is connected or that the historical timeout is resolved.
