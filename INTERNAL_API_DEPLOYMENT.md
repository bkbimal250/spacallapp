
# Internal Company API

The company CRM reads the existing PostgreSQL database through Django at /api/internal/v1/. The installed Internal API has no second data store or dedicated background processes. Company endpoints allow GET and execute business queries in PostgreSQL read-only transactions. Credential management and request audit metadata are separate writes. Existing clients, policies, wrapped encryption keys and audits remain in PostgreSQL.

## API contract

Send X-Client-ID and X-API-Secret over HTTPS. Existing API paths, branch scopes, phone masking, and the encrypted response envelope are retained. Decrypt AES-256-GCM using the client's key and the original UTF-8 AAD format 1:<client_id>:<key_id>:<request_id>:<status>. Keep the same server master and cursor signing keys during deployment.

- Call lists and exact number history fetch at most page_size + 1 rows with a signed keyset cursor. They can still be used without a date filter. Lists do not count the result set.
- Date filters use UTC, and custom date_to is inclusive. The configured client date limit applies up to 366 days. Summaries and daily analytics require a date filter. Unique numbers and call search without dates default to the latest 7 UTC days or the client's lower date limit. Supply explicit date bounds for older periods.
- For a PostgreSQL query timeout the API returns encrypted HTTP 503 with reason postgresql_query_timeout. Narrow the dates or branch scope before retrying. Rate limits still use the existing Django cache and client policy.
- Start on the first page after rollout. Ordering and deduplication use live PostgreSQL values. The date default and grouping results can differ from the retired read store.
- The legacy response fields synced_at, meta.last_synced_at, health.data.mongodb and health.data.sync are null. Health reports health.data.postgresql. The old administrator synchronization endpoint and tab are retired.

## Release steps on the VPS

Use the existing application checkout, Python virtual environment and deployment service names. The commands assume /srv/spacallapp and .venv. Keep INTERNAL_API_ENABLED=false in the private backend environment for the entire transition and reload the existing CRM web service to apply it. Keep POSTGRES_* and the existing Internal API server keys. Defaults for the bounded query and response size are:

    INTERNAL_API_ENABLED=false
    INTERNAL_API_STATEMENT_TIMEOUT_MS=3000
    INTERNAL_API_DEFAULT_PAGE_SIZE=50
    INTERNAL_API_MAX_PAGE_SIZE=200
    INTERNAL_API_ENCRYPTION_ENABLED=true

### Stop the retired worker before migrating

If the dedicated unit was installed, run:

    sudo systemctl disable --now calllog-internal-api-worker.service

If running a manually launched consumer, stop only the process consuming internal_api_sync. Remove old INTERNAL_SYNC_* and INTERNAL_MONGODB_* settings and the obsolete INTERNAL_API_AUDIT_RETENTION_DAYS setting from the deployed configuration. Restart the existing CRM Beat service after code rollout so it drops the old schedule. Keep the shared Redis broker, cache, and other workers. The release preserves Atlas and the database journal tables. It does not schedule further journal or API audit purges.

After validating the new release, archive the old unit file if it was installed. Run the dependency cleanup only in a virtual environment dedicated to this CRM:

    sudo mv /etc/systemd/system/calllog-internal-api-worker.service /etc/systemd/system/calllog-internal-api-worker.service.disabled
    sudo systemctl daemon-reload
    . /srv/spacallapp/.venv/bin/activate
    python -m pip uninstall pymongo

### Apply the forward migrations

Run in a maintenance window. Confirm free disk space for three PostgreSQL indexes. The committed schema uses a regular call_logs table. Check production table layout before indexing:

    cd /srv/spacallapp
    git status --short
    git rev-parse HEAD
    git pull --ff-only origin main
    . .venv/bin/activate
    export DJANGO_SETTINGS_MODULE=config.settings.prod
    python -m pip install -r requirements/prod.txt
    python manage.py check
    python manage.py makemigrations calllogs internal_api --check --dry-run
    python manage.py dbshell -- -c "SELECT relkind FROM pg_class WHERE oid = 'call_logs'::regclass"
    python manage.py migrate --plan

The expected relkind is r. If it is p, have the database operator plan concurrent builds on the partitions before applying the index migrations. PostgreSQL does not support CREATE INDEX CONCURRENTLY directly on a partitioned parent.

    python manage.py migrate internal_api 0008 --noinput
    python manage.py migrate calllogs 0011 --noinput
    python manage.py showmigrations calllogs internal_api

Internal API migration 0008 removes the six capture triggers and their function, pauses and disables the old control if it exists, and keeps the legacy sync-control, journal and heartbeat tables. It uses a two-second lock timeout so a blocked trigger removal rolls back and can be retried. Three separate concurrent migrations create indexes for global keyset pages, branch keyset pages, and exact phone history. Keep the feature disabled if any migration fails. A cancelled concurrent build can leave an invalid index. Inspect pg_index.indisvalid and remove only the affected invalid index using DROP INDEX CONCURRENTLY before retrying that migration.

### Build and publish the frontend

    cd /srv/spacallapp/frontend
    . "$HOME/.nvm/nvm.sh"
    nvm install
    nvm use
    npm ci --ignore-scripts
    npm rebuild esbuild --ignore-scripts=false --foreground-scripts
    VITE_API_BASE_URL=https://apibackend.mastercall.in/api/v1 npm run build

Use the CRM's existing publishing and restart procedures for the web service, frontend build, and its scheduler. Deploy the frontend and backend together so an old frontend does not continue requesting the retired administrator sync route. The CRM and Android routes under /api/v1/calllogs/ stay registered. Preserve the complete API path and OPTIONS requests through Nginx. Django continues to use the configured production CORS allowlist.

### Verify and enable

1. Verify calllogs migrations through 0011 and Internal API through 0008, inspect PostgreSQL index validity, and check that the CRM and Android call routes still behave as expected.
2. Confirm the management dashboard shows PostgreSQL connected and the Company API disabled. Verify CORS so the authorized CRM origin can send X-Client-ID and X-API-Secret.
3. On a staging database matching production, compare call history, latest-number ordering, masked phone fields, summary totals, and daily analytics against PostgreSQL. Use a scoped client, verify cross-branch denial, and capture timings for that client's date filters. Confirm the maximum date range fits the statement timeout on representative data.
4. Enable the Company API in the production environment only after those checks pass, reload the CRM web service, and verify the scoped company client can decrypt a paginated response. Monitor PostgreSQL load, query timeouts, HTTP errors, and request audit counts.

## Rollback

Set INTERNAL_API_ENABLED=false and reload the CRM web service. Preserve the three additive indexes and retained journal tables. Restore the previous frontend build and application revision through the existing release mechanism. Reversal of Internal API migration 0008 recreates the capture triggers with capture left disabled:

    python manage.py migrate internal_api 0007 --plan
    python manage.py migrate internal_api 0007 --noinput

Only reverse that migration if returning to the old synchronization design. Reinstall the previous revision's Python dependencies and restore the archived unit if needed. PostgreSQL remained the source throughout, so the retired read store may be stale. Reconcile and build a verified baseline before reopening the former API. Keep Atlas and journal data available for investigation.

## Capacity validation

Ran PostgreSQL 17.12 EXPLAIN (ANALYZE, BUFFERS) against 4,880,000 synthetic calls across 64 branches in dedicated local scratch databases. The list and summary timings were recorded on a temporary fixture. Unique-number timings were rechecked after the normalization change on an unlogged fixture with the same row count and branch/time indexes.

| Query | PostgreSQL execution time |
| --- | ---: |
| Latest 50 calls, all branches | 1.46 ms |
| Deep cursor page, one branch | 2.18 ms |
| Exact phone history | 1.78 ms |
| Summary, one branch over 31 days | 64.66 ms |
| Summary, all branches over 7 days | 507.74 ms |
| Unique numbers, one branch over 31 days | 526.50 ms |
| Unique numbers, all branches over 7 days | 1,699.62 ms |
| Unique numbers, all branches over 31 days | 8,177.67 ms |

The list plans used the global, branch or phone keyset indexes. The 31-day all-branch unique query exceeds the default 3-second budget on this fixture. Choose a shorter period or narrow to specific branches. These are query timings from synthetic data, without HTTP, encryption, live CRM traffic, or production I/O contention. They are not a VPS latency estimate.

Django checks and migration consistency passed. On local PostgreSQL, 20 backend tests passed, including branch isolation, AES-GCM, encrypted timeout handling and signed cursors. The journal migration was exercised forward, backward and forward again with a retained synthetic journal row. The frontend passed 13 unit tests, five Playwright tests, scoped lint and the production build.
