# Internal API production rollout

PostgreSQL is the source of truth. The existing Atlas database serves company API reads after a complete snapshot, journal replay and reconciliation. Keep INTERNAL_API_ENABLED=false until production data and scoped responses are verified.

## 1. Update the application

These commands assume /srv/spacallapp, a Python environment at .venv, and an existing NVM install for the deployment user. Substitute your actual path and service names. Confirm the checkout is clean and record the old revision and deployed frontend artifact for rollback.

```sh
cd /srv/spacallapp
git status --short
git rev-parse HEAD
git pull --ff-only origin main
. .venv/bin/activate
export DJANGO_SETTINGS_MODULE=config.settings.prod
python -m pip install -r requirements/prod.txt
python manage.py check
python manage.py makemigrations internal_api --check --dry-run
python manage.py migrate --plan
python manage.py migrate --noinput
python manage.py showmigrations internal_api
```

Confirm 0007_journal_trigger_defaults is applied before enabling capture. Do not regenerate server keys for an existing installation. In the private backend environment, verify CORS_ALLOWED_ORIGINS includes https://crm.mastercall.in, both MongoDB settings point to the intended existing destination, and the worker and scheduler use the same broker and environment as Django. Preserve any other explicitly authorized browser origins. Keep the company API flag off.

```sh
cd /srv/spacallapp/frontend
. "$HOME/.nvm/nvm.sh"
nvm install
nvm use
node --version
npm --version
npm ci --ignore-scripts
npm rebuild esbuild --ignore-scripts=false --foreground-scripts
npm audit
npm audit --omit=dev
VITE_API_BASE_URL=https://apibackend.mastercall.in/api/v1 npm run build
```

Publish dist using the existing CRM frontend mechanism. Reload only the CRM Django service using its current service name. The Node version activation is scoped to this shell. No global Node replacement or unrelated PM2 restart is needed. The esbuild script is allowlisted in package.json. The explicit rebuild also supports npm versions that do not enforce that policy.

### Verify the API proxy

Django is the source of CORS headers. Nginx should forward OPTIONS and preserve the full path, including /api. For an existing location /api/ block, proxy_pass should name the existing upstream without an appended URI. If a separate location handles /api/internal/ or /api/admin/, check that it follows the same rules. Keep the upstream private and overwrite forwarded scheme/host at the trusted proxy. For example, adapt this to your current virtual host:

```nginx
location /api/ {
    proxy_pass http://calllog_backend;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-Port $server_port;
    proxy_set_header X-Forwarded-For $remote_addr;
}
```

Check the deployed upstream using sudo nginx -t after any operator changes. Verify preflight with the company API flag off:

```sh
curl -i -X OPTIONS 'https://apibackend.mastercall.in/api/internal/v1/call-logs/' \
  -H 'Origin: https://crm.mastercall.in' \
  -H 'Access-Control-Request-Method: GET' \
  -H 'Access-Control-Request-Headers: x-client-id,x-api-secret'
curl -i -X OPTIONS 'https://apibackend.mastercall.in/api/admin/internal-api/synchronization/' \
  -H 'Origin: https://crm.mastercall.in' \
  -H 'Access-Control-Request-Method: POST' \
  -H 'Access-Control-Request-Headers: authorization,content-type'
curl -i 'https://apibackend.mastercall.in/api/v1/calllogs/'
```

Expect successful preflight with one Access-Control-Allow-Origin matching the CRM origin and the requested headers listed. Repeat with an untrusted origin and expect no allow-origin header. The CRM call list should reach authentication (normally 401 for anonymous traffic). Android Retrofit uses the same call list route and POST /api/v1/calllogs/sync/. Compare upstream status, request method, host, path, user agent and request ID to identify the original 404 caller. Avoid logging query strings or credentials. The reported path alone cannot identify the client or prove a proxy rewrite.

## 2. Initialize the destination once

Skip index/capture/snapshot initialization if already complete and healthy. Commands execute only when run explicitly. With the existing destination selected and the company API disabled, enable INTERNAL_SYNC_ENABLED in the backend environment and restart the CRM Django service and its existing Beat scheduler as needed to reload it. Avoid a second Beat instance.

```sh
cd /srv/spacallapp
. .venv/bin/activate
export DJANGO_SETTINGS_MODULE=config.settings.prod
python manage.py internal_api_ping
python manage.py internal_api_status
python manage.py internal_api_indexes
python manage.py internal_api_capture --enable
python manage.py internal_api_worker resume
python manage.py internal_api_backfill --max-batches 100 --sleep-ms 250
```

Repeat the backfill command until phase complete. A new capture session starts paused by design. Repeated enable calls preserve the already enabled control. Resume changes only the persisted replay switch, and automated replay waits for snapshot completion. PostgreSQL advisory locks serialize snapshot invocations, replay and reconciliation. A competing invocation can retry later. If a terminated process left a lease, allow up to five minutes for expiry before retrying. During initial setup, monitor journal growth and leave the dedicated worker stopped until the snapshot completes.

### Install the dedicated worker once

The unit uses the default internal_api_sync queue and concurrency 1. If you set a custom queue, edit the unit to match. Check redis broker network access with the existing private configuration, and ensure only this worker consumes the queue. Keep Beat on the existing CRM scheduler and leave other service definitions intact.

```sh
cd /srv/spacallapp
getent passwd calllog-sync >/dev/null || sudo useradd --system --user-group --no-create-home --shell /usr/sbin/nologin calllog-sync
sudo mkdir -p /srv/spacallapp/logs
sudo setfacl -m u:calllog-sync:rx /srv/spacallapp
sudo setfacl -m u:calllog-sync:r /srv/spacallapp/.env
sudo setfacl -m u:calllog-sync:rwx /srv/spacallapp/logs
sudo touch /srv/spacallapp/logs/django-error.log
sudo setfacl -m u:calllog-sync:rw /srv/spacallapp/logs/django-error.log
sudo -u calllog-sync test -x /srv/spacallapp/.venv/bin/celery
sudo install -m 0644 deploy/systemd/calllog-internal-api-worker.service /etc/systemd/system/
sudo systemd-analyze verify /etc/systemd/system/calllog-internal-api-worker.service
sudo systemctl daemon-reload
sudo systemctl enable --now calllog-internal-api-worker.service
sudo systemctl status calllog-internal-api-worker.service
sudo journalctl -u calllog-internal-api-worker.service -n 50
```

The account also needs read/traverse access to the checkout, its virtual environment and any required runtime files. Restrict writes to its log destination. Review existing deployment ACLs first. The worker and Beat need matching INTERNAL_SYNC_QUEUE and CELERY_BROKER_URL. In the existing CRM Beat log, confirm periodic incremental and reconciliation jobs are sent. Observe application task heartbeat independently from systemd process status.

### Verify data before enabling access

```sh
cd /srv/spacallapp
. .venv/bin/activate
export DJANGO_SETTINGS_MODULE=config.settings.prod
python manage.py internal_api_status
python manage.py internal_api_sync
python manage.py internal_api_reconcile --advance --limit 1000
python manage.py internal_api_status
```

The foreground commands each run one bounded batch. If the worker is busy, retry later. Repeat reconciliation until it reports a completed sweep. Address any missing or stale rows, retries, stale heartbeat or nonzero backlog. Compare PostgreSQL and MongoDB counts for representative dates and branches, including totals by call type and normalized unique numbers. Reconciliation checks call IDs and selected row fields. It does not independently recalculate all rollups. Verify deployment accuracy on representative isolated staging data before switching production company access on. Once that switch is made, smoke test with an approved scoped client and verify decrypt, expected rows, branch isolation and the request ID. Connection problems, expired status, or an incomplete snapshot must continue to fail closed.

## 3. Monitor and roll back

- Monitor pending and failed events, the oldest pending age, heartbeat, snapshot phase, reconciliation progress, drift, Redis queue depth, and API status counts and latency. A full sweep may take multiple scheduled batches, especially on a large database.
- To stop company reads, set INTERNAL_API_ENABLED=false and reload the CRM web service. Pause with python manage.py internal_api_worker pause. An in-progress replay batch may finish. To stop capture too, run python manage.py internal_api_capture --disable. Resume after an interruption only after reviewing any period with capture disabled.
- Stop only the dedicated worker with sudo systemctl stop calllog-internal-api-worker.service. Set INTERNAL_SYNC_ENABLED=false and reload the CRM processes that consume its settings. Keep the PostgreSQL journal and Atlas data for diagnosis.
- Redeploy the previous application revision and frontend artifact using the existing release process. Preserve additive migrations by default. Disable journal capture before any approved reversal of 0007, as the trigger requires those column defaults. Avoid history rewrites on shared main.

## Local verification and limits

The production proxy and VPS service names and logs were unavailable. No Atlas, VPS, production Redis or production PostgreSQL operations were performed. Local browser tests use fixtures. The repository verifies the CRM/Android URL registrations and localhost Django CORS behavior. The exact client and deployed cause of the reported 404 need the proxy access log.

| Check | Local result |
| --- | --- |
| Django checks and Internal API migration consistency | Passed. The isolated production-settings deployment check also completed with schema warnings and HSTS and development-secret warnings. |
| Internal API tests | 32 passed against loopback PostgreSQL and MongoDB. Coverage includes credential scope, AES-GCM, production CORS preflight, idempotent controls, lock contention, snapshot resume, replay retry, inserts, deletion, branch reassignment and PostgreSQL duration comparison. |
| Celery | Verified three sync schedules route to the dedicated queue. A local Redis worker answered ping, registered replay and reported only that queue. |
| Frontend | 14 Vitest tests and 5 Playwright tests passed. Scoped ESLint and Vite build passed. Full frontend lint reported 32 unrelated errors. |
| npm | Zero findings in the full and production-only audits. |

Node 24.18.0 and npm 11.12.0 were used for local validation. The full npm audit and the production-only audit both reported zero vulnerabilities at validation time. The lockfile upgrades Axios, React Router DOM/React Router, es-toolkit, form-data and follow-redirects along with the affected development packages. Repository-wide ESLint still reports 32 unrelated errors. Scoped Internal API lint and the production build passed.

Production-scale reconciliation throughput, representative contact and geography data, long-running worker operation and aggregate accuracy at 100K/500K/1M remain unverified. A change to a branch country can require a targeted data rebuild for local-format phone normalization. A paused worker stops new replay batches. An operator should disable company access when intentionally pausing synchronization for an extended period.

Use direct PostgreSQL connections or session pooling for the worker and management commands. Session advisory locks require a stable PostgreSQL session for the duration of an operation.
