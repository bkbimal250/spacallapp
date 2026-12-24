# Internal API implementation and rollout

## Local initialization verification

An isolated PostgreSQL and MongoDB integration test reproduced the trigger failure and passed after migration 0007. It exercised indexes, capture, paused task suppression, resume, interrupted and resumed snapshot batches, a source duration update, replay and reconciliation, management readiness and decrypted HTTP 200 call list, summary and unique-number responses. Tasks ran in process. The browser suite used fixtures. No Atlas initialization or live Celery deployment was performed. The Explorer warning remains appropriate for an uninitialized database. Earlier flag observations below are historical.

## MongoDB unavailable request investigation (2026-12-24)

- The supplied request ID `2be994cb-ba6e-4c4b-a489-0fdb8248dd0b` was not present in the available local Django logs, so its exact driver exception cannot be confirmed retrospectively.
- A fresh Django process loaded the configured Atlas URI, used 10000 ms connect and 15000 ms server-selection timeouts, and returned MongoDB `ping: ok`. It reported 0 of 6 required collections visible in `mastercall_internal`. PostgreSQL also has no sync-control row or worker heartbeat, and no snapshot or journal replay has completed. Connectivity is currently verified; company aggregate reads remain unavailable because their data and readiness state are not initialized.
- The local server initially had stale settings relative to `.env`. The current local `.env` has API and sync flags true; port 8000 was restarted to match those local settings. An unauthenticated GET to `/api/internal/v1/call-logs/` now returns HTTP 401, confirming the route is registered and enabled while still requiring client auth. The response exposes `X-Request-ID` to origin `http://localhost:5173`. No production settings or records were changed.
- The latest read-only check found PostgreSQL source call records exist, but there is no `SyncControl` row, no `SyncHeartbeat` row, no pending journal events, and no Mongo snapshot, journal, or reconciliation state. MongoDB ping succeeded, while 0 of 6 required collections were visible. `INTERNAL_SYNC_ENABLED=true` only enables task configuration; it does not enable capture or start Celery.
- The screenshot's HTTP 200 with an empty `call-logs` list came from a backend gap: that direct-read route did not call the readiness guard used by summaries and unique-number reads. All Company API data routes now fail closed through the same Mongo readiness check; only health remains available before readiness. A missing snapshot returns an encrypted HTTP 503 (`historical_snapshot_incomplete`) instead of a misleading empty success. No snapshot, replay, or reconciliation was started.
- The worker appeared paused because the absent `SyncControl` row is intentionally interpreted as `capture_enabled=false` and `paused=true`. The local process scan found no Celery worker or beat process, and no heartbeat exists. Enabling capture is a separate explicit control; the backfill command also requires capture enabled and replay unpaused. Those state changes were not performed.
- SRV discovery was intermittent with the old 3000 ms timeout. This is a plausible cause of the displayed server-selection or unreachable error, but the missing request log prevents assigning that exact cause to the supplied request ID. The gateway now reports separate safe reason categories for server-selection and network timeouts, invalid URI configuration, MongoDB authentication and authorization failures, query timeouts, and aggregate-readiness failures.
- The registered route `/api/internal/v1/call-logs/` matches the tester URL. The HTTP 404 is produced by the backend feature-flag guard, before authentication or MongoDB access. The tester now reads the management `api_enabled` value, blocks Send and pagination when disabled or unverified, and explains that MongoDB connectivity is independent of the Company API flag. Django already attaches `X-Request-ID`, but CORS did not expose it to the frontend origin; the base setting now exposes this non-sensitive header and Request details display it.

## Stabilization progress (local verification)

The Django-loaded Atlas SRV URI was tested without printing it or credentials. It matches the process `INTERNAL_MONGODB_URI`; a PyMongo ping through Django settings returned `ok: 1` with a 15-second server-selection timeout. SRV resolution was intermittent under the prior 3000 ms selection timeout and also timed out on some direct attempts. The local `.env` now uses a 10000 ms connect timeout and 15000 ms server-selection timeout. No Atlas writes, index creation or backfill were performed.

The configured database is `mastercall_internal`, but read-only Atlas metadata listed only `admin` and `local`; `mastercall_internal` was not listed. `list_collection_names()` on the configured database returned no visible collections, so required collections, Atlas indexes, and snapshot state cannot be inspected. This is consistent with an uninitialized target database; whether the database name is wrong or the Atlas user lacks visibility still needs confirmation. Django/PostgreSQL metadata also showed no `SyncControl`, pending or processed journal rows, or worker heartbeat. Historical backfill and journal replay have not run. A successful ping therefore confirms network/auth reachability only; it does not establish initialized data or aggregate readiness.

Isolated local Docker services were started on loopback ports 55439 (PostgreSQL 17) and 27028 (MongoDB 7), with names `codex-internal-api-pg-test` and `codex-internal-api-mongo-test`. All project migrations, including the trigger migration, applied successfully to the isolated PostgreSQL database. This confirms migration execution, not concurrent trigger correctness or overhead.

Historical backfill now has resumable `calls`, `days`, `unique`, and `complete` phases. Completion is recorded only after daily and unique rollups finish. Dimensions are written in bounded batches and call batches fetch only their referenced branches. A heartbeat renews the backfill lease. Incremental call replay now rebuilds affected daily slices and unique-number totals, including old journal metadata on retries. Processed journal retention is bounded to 1000 acknowledged rows per hourly task, with a configurable 30-day retention; unprocessed rows are excluded.

Real MongoDB verification passed for 10,000 synthetic calls: daily and unique totals, repeat execution without double-counting, duration correction, and deletion repair. The opt-in integration test uses a randomly named local database and deletes only that test database afterward. Run with `INTERNAL_TEST_MONGO_URI=mongodb://127.0.0.1:27028` and `python manage.py test apps.internal_api`. Current result: 29 tests passed, including empty-success prevention, route-gate, request-ID CORS, and MongoDB failure-category regression tests. No 100,000/500,000/1,000,000 record benchmark or API latency claim has been made.

Stabilization is still in progress: branch/country-change repair, end-to-end snapshot/journal interruption tests, aggregate-backed API queries, concurrent trigger verification, explain plans and staged performance benchmarks remain required. Existing limitations below should be read with this progress update; historical rollup functions now exist and passed the isolated test, but complete pipeline correctness is not yet established.

## Existing system audit

- Backend is Django/DRF with PostgreSQL as `default`; Celery uses Redis and an application-owned default queue. The new MongoDB pool is created only when an Internal API read, health check, or synchronization operation needs it.
- The frontend in this checkout is **React + Vite**, not Vue. The Super Admin menu and page therefore use the existing React layout and JWT management authentication.
- `CallLog.id` and branch/location IDs are UUIDs. `CallLog` has `updated_at`, but Android synchronization uses `bulk_create(ignore_conflicts=True)`, and bulk deletion uses a queryset delete. A model `save()` hook would miss these mutations. `Branch` is soft-deleted. States store country as text; there is no Country model. Branch location FKs are nullable and legacy text fields remain.
- An approved PostgreSQL trigger migration journals call, branch, contact, state, city and area inserts, updates and deletes in the same transaction as source writes. A separate worker replays unprocessed rows. The trigger checks `SyncControl.enabled` and is inert by default. PostgreSQL remains the source of truth; no MongoDB write is in the Android ingestion path.
- No existing Redis keys or queues are cleared. The dedicated queue is `internal_api_sync` when `INTERNAL_SYNC_ENABLED=true`.

## What is implemented

- PostgreSQL API clients, hashed secrets, wrapped per-client AES-256 keys, scoped permissions, rate/page/date limits, expiry, IP allowlists, usage metadata and security audit metadata.
- Disabled-by-default client-facing routes under `/api/internal/v1/` and Super Admin JWT routes under `/api/admin/internal-api/`.
- MongoDB-only read paths, branch access enforcement, signed client-bound call cursors, no-store encrypted success and authenticated-error responses, UTC date presets, and controlled 503 errors when MongoDB fails.
- An explicit resumable UUID-keyset snapshot command, a PostgreSQL change journal, an idempotent event replayer with a PostgreSQL advisory lock and Celery retries, and MongoDB indexes. Event replay recomputes affected daily and number stats rather than incrementing counters. A bounded rolling reconciliation checks UUID ranges every five minutes when synchronization is running.
- A React Super Admin page with overview, clients, permissions, sync controls, audit and basic documentation.

## MongoDB documents and indexes

`countries`, `states`, `cities`, `areas`, and `branches` use string `source_id` unique indexes. Country IDs are normalized country names because PostgreSQL has no Country table. `call_logs` uses the PostgreSQL UUID string as `source_id`; timestamps are BSON datetimes. It includes branch and geography fields, phone number, a conservative normalized phone number, call type, duration, and source/sync timestamps. Ambiguous local numbers are not merged. A valid Indian 10-digit mobile number is normalized only when the branch's structured country is India.

The explicit index command creates call indexes on `(call_time, source_id)`, `(branch_id, call_time, source_id)`, `(normalized_phone_number, call_time, source_id)`, and `(call_type, call_time)`. It also creates indexes for branches, `unique_numbers`, `daily_call_stats`, and `daily_number_stats`. `sync_state` stores snapshot and journal progress. MongoDB collection creation is implicit on first write; the index command creates collections even before a snapshot.

## Authentication and encrypted responses

Send `X-Client-ID` and `X-API-Secret` over HTTPS. Each client is deny-by-default and has either explicit branch UUIDs or Super Admin-granted all-branch access. Client-facing responses use AES-256-GCM. The JSON envelope contains `version`, `encrypted`, `algorithm`, `key_id`, `request_id`, `nonce`, `ciphertext`, and `tag`. All binary values are standard base64. Concatenate decoded ciphertext and tag for AES-GCM. AAD is the UTF-8 bytes of `1:<client_id>:<key_id>:<request_id>:<HTTP status>`.

Python:

```python
import base64, json
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

envelope = response.json()
aad = f"1:{client_id}:{envelope['key_id']}:{envelope['request_id']}:{response.status_code}".encode()
plaintext = AESGCM(base64.b64decode(client_key_base64)).decrypt(
    base64.b64decode(envelope['nonce']),
    base64.b64decode(envelope['ciphertext']) + base64.b64decode(envelope['tag']),
    aad,
)
data = json.loads(plaintext)
```

Node.js:

```js
import { createDecipheriv } from 'node:crypto';
const aad = Buffer.from(`1:${clientId}:${body.key_id}:${body.request_id}:${status}`);
const decipher = createDecipheriv('aes-256-gcm', Buffer.from(clientKeyBase64, 'base64'), Buffer.from(body.nonce, 'base64'));
decipher.setAAD(aad);
decipher.setAuthTag(Buffer.from(body.tag, 'base64'));
const result = JSON.parse(Buffer.concat([decipher.update(Buffer.from(body.ciphertext, 'base64')), decipher.final()]).toString());
```

Example request:

```sh
curl -H 'X-Client-ID: mc_example' -H 'X-API-Secret: secret-from-one-time-display' 'https://api.example.com/api/internal/v1/call-logs/?date_filter=today&page_size=50'
```

Client keys must stay in backend secret storage, not browser JavaScript. Create/rotation endpoints display credentials once. Rotation immediately invalidates the previous secret or encryption key. Invalid credentials receive a minimal plaintext 401 because the server cannot select a trusted client key. An authenticated response never falls back to plaintext business data.

## Routes and filters

Implemented GET routes: `countries/`, `states/`, `cities/`, `areas/`, `branches/`, `call-logs/`, `call-logs/<uuid>/`, `call-logs/summary/`, `unique-numbers/`, `unique-numbers/history/`, `search/`, `analytics/daily/`, `health/`. Permission identifiers mirror route names except `call-logs-summary`, `unique-numbers-history`, and `analytics-daily`.

Applicable filters: `country_id`, `state_id`, `city_id`, `area_id`, `branch_id` (repeat or comma-separate), `call_type`, `phone_number`, `search`, `date_filter`, `date_from`, `date_to`, `cursor`, `page_size`. Date presets: `today`, `yesterday`, `last_7_days`, `last_30_days`, `this_week`, `last_week`, `this_month`, `last_month`, `custom`. Dates are **UTC reporting days**, including for Dubai and India branches; timestamps remain UTC. Custom dates use `YYYY-MM-DD` and an inclusive start/exclusive end. The client date limit applies. Phone lookup and indexed `+` phone prefix search require full phone access. Global search also supports indexed name prefixes for contacts, branches and geographical names. Search returns categorized previews by default; add `category=call_logs|branches|countries|states|cities|areas` to use a signed cursor for one category.

Management routes: `overview/`, `clients/`, `clients/<client_id>/`, `clients/<client_id>/rotate/secret/`, `clients/<client_id>/rotate/key/`, `clients/<client_id>/revoke/`, `audit/`, `synchronization/`, and `branch-choices/`. The synchronization POST actions are `enable_capture`, `disable_capture`, `pause`, `resume`, and `trigger`. All require the existing Super Admin JWT; state-changing management actions are security audited. Management routes remain available when company API access is disabled.

## Manual rollout (no commands have been run in production)

1. Provision MongoDB or Atlas separately. Size disk for a full call-log copy, journal growth and indexes. Start with a dedicated worker at concurrency 1 and monitor PostgreSQL journal write overhead, MongoDB disk and API latency. Supply all `.env.example` Internal API values. Generate two independent 32-byte URL-safe base64 server keys for `INTERNAL_API_MASTER_KEY` and `INTERNAL_API_CURSOR_SIGNING_KEY`; do not reuse Django's `SECRET_KEY`.
2. Review migration `0003` trigger overhead on a staging dataset that matches production ingestion. Apply all additive Internal API migrations during an approved production change window: `python manage.py migrate internal_api`. Migrations `0005` and `0006` add revocation metadata, synchronization diagnostics/heartbeat, and security audit metadata.
3. Keep `INTERNAL_API_ENABLED` and `INTERNAL_SYNC_ENABLED` independent. The former gates company-facing API routes; the latter gates synchronization tasks and recovery controls. Set either only after its own dependencies are ready. Run `python manage.py internal_api_ping` and `python manage.py internal_api_indexes` explicitly before sync.
4. **Before enabling capture**, verify migration `0007_journal_trigger_defaults` is applied. It sets PostgreSQL defaults for retry fields omitted by the trigger. Without it, captured CRM writes can fail. Keep Company API off. With synchronization configured, use Synchronization → Enable capture → Resume worker. Resume must precede the snapshot. Keep the dedicated queue consumer stopped during the initial snapshot to avoid racing historical writes. Monitor journal growth.
5. Run `python manage.py internal_api_backfill --max-batches 100 --sleep-ms 250` repeatedly until phase complete and snapshot_complete_at are both present. Start the dedicated worker with `celery -A config worker -Q internal_api_sync --concurrency=1` and verify the scheduler is running with sync configured. Drain the journal, check failures, verify a fresh successful worker signal and reconciliation, and compare source counts and branch scopes before enabling company access. Disable capture before reversing 0007.
   Read-only status: `python manage.py internal_api_status`. One bounded foreground replay: `python manage.py internal_api_sync`. Bounded read-only comparison: `python manage.py internal_api_reconcile --after-id 00000000-0000-0000-0000-000000000000 --limit 1000`; continue with the reported cursor. These commands do not start a historical snapshot automatically.
   For a staging load test, set `INTERNAL_API_BENCH_CLIENT_ID`, `INTERNAL_API_BENCH_SECRET`, and `INTERNAL_API_BENCH_KEY_BASE64` in the benchmark process environment, then run `python manage.py internal_api_benchmark 'https://staging.example.com/api/internal/v1/call-logs/?date_filter=today' --requests 1000 --concurrency 10`. It measures full HTTP latency through authentication and encryption, decryption validity, throughput and synchronization lag. Observe CPU and memory separately on the API and MongoDB hosts.
6. To roll back, POST `pause` then `disable_capture` (or run `python manage.py internal_api_capture --disable`), set both Internal API flags false, and stop the dedicated worker. Existing PostgreSQL and application endpoints continue operating. Retain MongoDB and journal for investigation; do not drop them as an automatic rollback step.

## Known limitations and required validation

- Isolated MongoDB and PostgreSQL services are available locally, but there is no production-representative dataset. No p50/p95/p99, throughput, CPU, memory or sync-lag benchmark can be claimed. Run a staging load test before production enablement.
- `unique-numbers/`, summaries and daily analytics read the daily rollup collections when a date range is supplied and the unique-number rollup otherwise. They require a complete call snapshot, a recent successful worker heartbeat, and a recent gap-free reconciliation recorded in MongoDB. Live scale performance and explain plans remain unverified. Categorized search previews return at most 20 results per category; category-specific requests have cursors. Branch geography changes update denormalized names but do not re-normalize historical local phone numbers when a branch changes country.
- The unique-number list groups matched rollup rows before applying its signed keyset cursor; no production-scale explain plan or pagination benchmark has been run. API callers must provide phone lookups in E.164 form (a `+` prefix and country code), matching the stored normalized number. Full phone access is required and returns 403 when absent; malformed/local-format phone input returns 400.
- API usage audit writes are best effort. Usage audit has ID keyset pagination, while the security-change list displays the latest 100 changes. IP allowlists inspect the application server's `REMOTE_ADDR`; configure trusted proxy networking appropriately before relying on them.
- Journal capture starts only after the explicit `enable_capture` action. Changes made while capture is off need a fresh snapshot/reconciliation. The snapshot command is intentionally bounded and never runs at deployment. Snapshot totals and subsequent journal processing are idempotent at the document level, but the `processed` progress counter is operational metadata, not a verified source count. Reconciliation is read-only and examines one UUID range at a time; mismatches require manual investigation or a controlled replay.

## Frontend implementation progress (local)

The React Internal API module has separate dashboard, client management, access matrix, synchronization, usage/audit, API tester, and endpoint documentation views. `InternalAPI.jsx` is a small tab container. Management requests resolve against the API origin so a shared Axios base ending in `/api/v1` cannot produce `/api/v1/api/admin/internal-api/...`. The actual management URL is `/api/admin/internal-api/`; the company API URL is `/api/internal/v1/`. Management reads use the existing authenticated Axios client, are abortable on unmount, and do not continuously poll.

Client management supports create, policy edit, branch and endpoint scopes, enable/disable, permanent revoke, and secret/key rotation. Credential creation/rotation has one-time display; revocation is permanent and security audited. The company API tester accepts credentials in password fields, calls the configured API origin only when the management API flag is enabled, shows a sanitized request header view plus raw envelope and decrypted response, and does not persist credentials or keys in browser storage. It blocks requests while the flag is disabled or its state is unavailable; server authentication and client scopes remain authoritative.

The UI uses the actual `/api/admin/internal-api/` and `/api/internal/v1/` route contracts. The Super Admin management routes remain available when `INTERNAL_API_ENABLED=false`; they report the company API flag while company-facing gateway access stays disabled. `INTERNAL_SYNC_ENABLED` independently gates synchronization tasks and controls. Management requests still require an authenticated Super Admin. Backfill status reports phase, call count/percentage and completed rollup counts; per-rollup total estimates are unavailable. Failed event rows show event identifiers and sanitized exception class only. No management backfill trigger is exposed.

### Frontend validation performed

- Route contract: Axios has `VITE_API_BASE_URL` ending in `/api/v1`; the service now resolves management URLs from the origin, yielding `/api/admin/internal-api/overview/`, `/clients/`, `/audit/`, `/branch-choices/`, and `/synchronization/`. Django registers these at the root `/api/admin/internal-api/`. Company endpoints remain under `/api/internal/v1/`.
- Local HTTP verification: authenticated Super Admin requests to overview, clients, audit, branch choices, and synchronization each returned HTTP 200 against an isolated local Django/PostgreSQL/MongoDB setup. Anonymous requests returned 401; a non-Super Admin returned 403. `/api/v1/api/admin/internal-api/clients/` returned 404, confirming that the former duplicated-prefix URL is wrong. The company API health route returned 404 while `INTERNAL_API_ENABLED=false`, as intended.
- Flags: the ignored local `.env` had both flags true before this turn. They are now set to false, matching `.env.example`; no production environment was changed. Django check and isolated verification use both false, while test cases opt into needed settings with test-only overrides. No production record, backfill, or synchronization job was changed or run. Admin management reads remain separately authorized; sync tasks and controls use `INTERNAL_SYNC_ENABLED`.
- Local services: isolated PostgreSQL (`127.0.0.1:55439`) and MongoDB (`127.0.0.1:27028`) containers were used for tests. The configured non-loopback PostgreSQL database was not written; its read-only migration listing showed 0005 applied and 0006 pending. Additive migrations 0005 and 0006 were present in the isolated test schema. Atlas ping succeeded through the Django URI at the increased timeout, but its selected database is uninitialized as described above.
- Django `manage.py check`: passed with the project virtual environment.
- Backend `manage.py test apps.internal_api`: passed against isolated PostgreSQL and local MongoDB, 29 tests. This includes management permission/route tests, company-client workflow (credentials, encryption, rotation, expiry, disable/revoke and branch isolation), aggregate integration tests, readiness gating for call-log lists, safe MongoDB failure-category coverage, and request-ID CORS exposure.
- Frontend module ESLint: `npm exec eslint -- src/modules/internal-api tests/browser playwright.config.js vitest.config.js` passed.
- Frontend unit tests: `npm run test -- --run` passed, 14 tests across 5 files, including Mongo connectivity versus aggregate readiness display and prevention of requests while the Company API flag is disabled or unavailable.
- Playwright browser suite: `npm run test:e2e -- --workers=1` passed, 5 tests including onboarding/API response handling, disabled-flag request prevention despite a connected-MongoDB fixture, and 375 px, 768 px, and 1440 px viewport checks. The browser suite uses isolated route fixtures; it does not claim a live-browser session against the running Django server.
- Sync status UI test: verifies that successful MongoDB ping is displayed separately from incomplete aggregate readiness.
- `npm run build`: passed with Vite. Browserslist reported stale local `caniuse-lite` metadata; this did not block the build.
- Repository-wide lint still reports 32 errors and 12 warnings in unrelated CRM modules. Those files were left unchanged.

### API tester integration diagnosis and correction

- The prior company gateway caught every PyMongo error and returned the same `mongodb_unreachable` reason, including authentication, authorization, invalid URI, and query errors. The supplied request cannot be mapped to a server exception because its request ID is absent from the available logs. Fresh Django connectivity currently succeeds with a 15-second timeout; the configured database still has no visible collections or snapshot state. With sync enabled, that produces `historical_snapshot_incomplete` after a successful ping. CRM monitoring uses separate endpoints and does not validate Atlas.
- The gateway now logs only the request ID, endpoint, safe reason category, and exception class, and encrypts a sanitized 503 reason for authenticated clients where response encryption is available. It distinguishes configuration, server-selection timeout, network timeout, connection loss, authentication, authorization, query timeout, MongoDB operation, aggregate-readiness, and unexpected backend failures. It does not return exception text or connection details.
- Aggregate reads fail closed when sync is disabled or the MongoDB status documents do not report a completed snapshot, fresh successful worker heartbeat, acceptable replay lag/no retry error, and recent gap-free reconciliation. The incremental task now writes a best-effort worker signal to MongoDB for company read readiness; admin health continues to use its PostgreSQL heartbeat. No PostgreSQL business records or read-time fallback are introduced.
- The previous phone parameter parser treated missing full-phone permission as a validation error (400) and accepted local-format numbers that do not match the stored normalized E.164 number. It now returns 403 for missing phone permission and 400 with a country-code format message for malformed/local numbers. `phone_number` remains supported by call-log summary, unique-number, history, and analytics filters when policy permits it; unknown endpoint parameters are rejected explicitly.
- Isolated MongoDB index verification succeeded and the temporary verification database was dropped afterward. Expected indexes were present for `call_logs`, `daily_call_stats`, `daily_number_stats`, `unique_numbers`, and `branches`. Atlas index verification is unavailable because those collections do not exist in the configured database; no indexes were created there.
- Backend tests performed real authenticated company API calls for `call-logs/summary/?date_filter=today` and `unique-numbers/?date_filter=today&phone_number=+919876543210&call_type=incoming`; AES-GCM envelopes decrypted successfully. Tests also assert 400 for local phone format/unsupported parameters, 403 for masked phone access, and encrypted 503 for incomplete aggregate readiness. These tests use isolated PostgreSQL and MongoDB, not Atlas.

### Outstanding frontend/backend dependencies

- Permanent revoke, sanitized failed-event details, task heartbeat, call snapshot progress, sync lag, and conservative aggregate readiness are implemented and covered by backend tests. These health signals describe application task activity; they do not prove a separate Celery process is alive unless that process updates the recorded heartbeat. A missing PostgreSQL `SyncControl` row is now displayed as “Not initialized” rather than “Paused.”
- Backfill rollup phase counts have no total estimate, so only call snapshot percentage is available. No management backfill trigger is exposed.
- Branch choice response is capped at 5,000 records. The UI warns when `has_more` is true, but scopes beyond the returned choices require backend pagination/search support.
- Atlas ping through Django is verified, but the configured database is not visible with its expected collections. The selected Atlas database, collection permissions, indexes, and production readiness remain unverified; no Atlas write was attempted.
- Historical branch-change rollup rebuilding, PostgreSQL-to-Mongo aggregate accuracy comparison, concurrency/retry recovery at production scale, 100K/500K/1M benchmarks, and end-to-end synchronization against representative data remain unresolved. Local tests do not establish these production conditions; the service is not declared production ready.
