import React, { useState } from 'react';
import { errorMessage, internalApiService } from '../services/internalApiService';
import { formatDate, formatNumber } from '../utils/format';
import { Badge, Button, Card, EmptyState } from './ui';

const actions = [
    { id: 'enable_capture', label: 'Enable capture', help: 'Starts journaling source changes. Worker remains paused.' },
    { id: 'disable_capture', label: 'Disable capture', help: 'Stops new journal events and pauses the worker.' },
    { id: 'pause', label: 'Pause worker', help: 'Stops replay while capture can continue.' },
    { id: 'resume', label: 'Resume worker', help: 'Starts journal replay after capture is enabled.' },
    { id: 'trigger', label: 'Queue journal replay', help: 'Queues one incremental replay task. Does not run a historical backfill.' },
];
const mongodbDetail = {
    reachable: 'MongoDB ping succeeded. Snapshot and aggregate readiness are reported separately.',
    uri_missing: 'No MongoDB URI is configured on the Django server.',
    configuration_incomplete_or_invalid: 'MongoDB or encryption configuration is incomplete or invalid.',
    connection_failed: 'The configured MongoDB server could not be reached. Check Atlas SRV DNS and network access.',
};
const readinessDetail = {
    synchronization_disabled_or_paused: 'Synchronization is disabled or capture is paused.',
    mongodb_sync_state_unavailable: 'MongoDB responds to ping, but synchronization state could not be read.',
    historical_snapshot_incomplete: 'The historical snapshot and rollups have not completed.',
    worker_heartbeat_missing_stale_or_failed: 'Worker heartbeat is missing, stale, or reports an error.',
    reconciliation_unavailable_or_stale: 'Waiting for a complete reconciliation scan or a fresh checkpoint.',
    reconciliation_gaps: 'Reconciliation found missing or stale records.',
    journal_backlog: 'Journal replay is behind.',
};

export default function SyncPanel({ sync, onChanged, notify }) {
    const [busy, setBusy] = useState(false);
    const run = async (action) => {
        if (!window.confirm(`${actions.find(item => item.id === action).label}? This changes synchronization state.`)) return;
        setBusy(true);
        try { await internalApiService.syncAction(action); notify('Synchronization action accepted.'); await onChanged(); }
        catch (error) { notify(errorMessage(error, 'Synchronization action failed.'), 'error'); }
        finally { setBusy(false); }
    };
    if (!sync) return <Card title="Synchronization"><EmptyState title="Status unavailable" detail="The backend synchronization endpoint did not return a status payload." /></Card>;
    const controlMissing = sync.control_exists === false;
    const workerControl = controlMissing ? 'Not initialized' : sync.paused ? 'Paused' : sync.capture_enabled ? 'Unpaused' : 'Not active';
    const controlDetail = controlMissing
        ? 'No SyncControl row exists. Enable capture before resuming replay.'
        : sync.capture_enabled
            ? (sync.paused ? 'Capture is enabled, but journal replay is paused.' : 'Capture and replay control are enabled; check the task heartbeat to verify a worker is running.')
            : 'Journal capture is disabled, so PostgreSQL changes are not being recorded.';
    const available = {
        enable_capture: !sync.capture_enabled,
        disable_capture: sync.capture_enabled,
        pause: sync.capture_enabled && !sync.paused,
        resume: sync.capture_enabled && sync.paused,
        trigger: sync.capture_enabled && !sync.paused && sync.snapshot_state?.complete,
    };
    return <div className="space-y-4">
        {sync.mongodb === 'up' && !sync.snapshot_state?.complete && <Card title="Initialize call data">
            <ol className="list-decimal space-y-2 pl-5 text-sm text-text-primary">
                <li>Confirm the destination database and create its indexes with <code>internal_api_indexes</code>.</li>
                <li>Enable capture, then resume replay. Confirm the dedicated worker and scheduler are running.</li>
                <li>Run <code>internal_api_backfill</code> in bounded batches until the snapshot is complete. Replay alone cannot import older calls.</li>
                <li>Refresh status and verify replay, worker heartbeat and reconciliation before serving calls.</li>
            </ol>
        </Card>}
        <Card title="MongoDB and journal status" description="These values come from the authenticated management synchronization endpoint.">
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                <Status label="MongoDB connection" value={{ up: 'Connected', not_configured: 'Not configured', unreachable: 'Unreachable' }[sync.mongodb] || 'Unavailable'} detail={mongodbDetail[sync.mongodb_reason] || (sync.mongodb === 'up' ? mongodbDetail.reachable : 'MongoDB connection state was not reported.')} tone={sync.mongodb === 'up' ? 'good' : sync.mongodb === 'not_configured' ? 'warn' : 'bad'} />
                <Status label="Company API feature flag" value={sync.api_enabled ? 'Enabled' : 'Disabled'} tone={sync.api_enabled ? 'good' : 'warn'} />
                <Status label="Sync feature flag" value={sync.configured ? 'Enabled' : 'Disabled'} tone={sync.configured ? 'good' : 'warn'} />
                <Status label="Journal capture" value={sync.capture_enabled ? 'Enabled' : 'Disabled'} detail={controlMissing ? 'No sync control row exists; source change capture is not initialized.' : undefined} tone={sync.capture_enabled ? 'good' : 'warn'} />
                <Status label="Worker control" value={workerControl} detail={controlDetail} tone={controlMissing || sync.paused || !sync.capture_enabled ? 'warn' : 'neutral'} />
                <Status label="Pending events" value={formatNumber(sync.pending_events)} />
                <Status label="Last successful replay" value={formatDate(sync.sync_state?.last_synced_at)} />
                <Status label="Snapshot completion" value={formatDate(sync.snapshot_state?.snapshot_complete_at)} />
                <Status label="Reconciliation missing / stale" value={sync.reconcile_state ? `${formatNumber(sync.reconcile_state.missing)} / ${formatNumber(sync.reconcile_state.stale)}` : 'Unavailable'} />
                <Status label="Synchronization lag" value={`${formatNumber(sync.sync_lag_seconds)} seconds`} />
                <Status label="Task heartbeat" value={sync.worker_heartbeat ? `${sync.worker_heartbeat.fresh ? 'Fresh' : 'Stale'} · ${formatDate(sync.worker_heartbeat.last_seen_at)}` : 'Unverified'} tone={sync.worker_heartbeat?.fresh ? 'good' : 'warn'} />
                <Status label="Aggregate readiness" value={sync.aggregate_readiness?.state || 'Unverified'} detail={readinessDetail[sync.aggregate_readiness?.reason] || sync.aggregate_readiness?.reason || 'Readiness reason was not reported.'} tone={sync.aggregate_readiness?.state === 'ready' ? 'good' : sync.aggregate_readiness?.state === 'not_ready' ? 'bad' : 'warn'} />
            </div>
        </Card>
        <Card title="Historical backfill progress" description="Progress comes from the resumable snapshot checkpoint. Calls expose a percentage; rollup phases report completed unit counts because the backend does not estimate their totals.">
            {sync.snapshot_state ? <div className="space-y-3"><div className="flex flex-wrap justify-between gap-2 text-sm"><span>Phase: <strong>{sync.snapshot_state.phase || 'unstarted'}</strong></span><span>Calls: {formatNumber(sync.snapshot_state.calls_processed)} / {formatNumber(sync.snapshot_state.calls_total)}{sync.snapshot_state.calls_percent == null ? '' : ` (${sync.snapshot_state.calls_percent}%)`}</span></div>{sync.snapshot_state.calls_percent != null && <div className="h-2 overflow-hidden rounded-full bg-background"><div className="h-full rounded-full bg-primary transition-all" style={{ width: `${sync.snapshot_state.calls_percent}%` }} /></div>}<div className="grid gap-2 sm:grid-cols-3 text-sm"><p className="rounded bg-background p-3">Daily rollups: {formatNumber(sync.snapshot_state.daily_rollups_processed)} {sync.snapshot_state.daily_complete_at ? '· complete' : '· in progress'}</p><p className="rounded bg-background p-3">Unique rollups: {formatNumber(sync.snapshot_state.unique_rollups_processed)} {sync.snapshot_state.phase === 'complete' ? '· complete' : '· pending / in progress'}</p><p className="rounded bg-background p-3">Last checkpoint: {formatDate(sync.snapshot_state.last_synced_at)}</p></div></div> : <EmptyState title="No backfill checkpoint reported" detail="A historical backfill has not started, or MongoDB status is unavailable." />}
        </Card>
        <Card title="Failed synchronization events" description="Only event identifiers and sanitized exception class names are shown. Event payloads and call data are not exposed.">
            {sync.failed_events?.length ? <div className="overflow-x-auto"><table className="w-full min-w-[720px] text-left text-sm"><thead className="bg-background text-xs uppercase text-text-secondary"><tr><th className="p-3">Event</th><th className="p-3">Entity / action</th><th className="p-3">Attempts</th><th className="p-3">Last error</th><th className="p-3">Last attempted</th></tr></thead><tbody>{sync.failed_events.map(item => <tr key={item.id} className="border-t border-border"><td className="p-3 font-mono text-xs">{item.id}</td><td className="p-3">{item.entity} / {item.action}</td><td className="p-3">{item.attempt_count}</td><td className="p-3">{item.last_error_code || 'Unknown'}</td><td className="p-3">{formatDate(item.last_attempt_at)}</td></tr>)}</tbody></table></div> : <EmptyState title={sync.failed_event_count ? 'More failed events are not in this page' : 'No failed synchronization events reported'} detail={sync.failed_event_count ? `Showing the latest ${sync.failed_events?.length || 0} of ${sync.failed_event_count}.` : 'The backend returned no retry-failed events.'} />}
        </Card>
        <Card title="Authorized recovery actions" description="Only actions currently supported by the Super Admin backend are shown. Enabling capture and replay can write to the configured MongoDB destination.">
            <p className="mb-3 text-xs text-text-secondary">The backend reports pause control state, not a live Celery worker heartbeat. “Unpaused” does not verify a worker process is online.</p>
            <div className="grid gap-3 sm:grid-cols-2">{actions.map(item => <div key={item.id} className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border p-3"><div className="min-w-0"><p className="font-medium">{item.label}</p><p className="mt-1 text-xs text-text-secondary">{item.help}</p></div><Button variant={item.id.includes('disable') ? 'danger' : 'quiet'} disabled={busy || !available[item.id] || (!sync.configured && !['disable_capture', 'pause'].includes(item.id))} onClick={() => run(item.id)}>{item.label}</Button></div>)}</div>
            {!sync.configured && <p className="mt-3 rounded-lg bg-amber-100 p-3 text-sm text-amber-900 dark:bg-amber-950 dark:text-amber-200">Enable synchronization in the backend configuration to start capture, resume or queue replay. Emergency pause and disable remain available.</p>}
        </Card>
    </div>;
}

function Status({ label, value, tone = 'neutral', detail }) { return <div className="rounded-lg border border-border p-3"><p className="text-xs uppercase tracking-wide text-text-secondary">{label}</p><div className="mt-2"><Badge tone={tone}>{value}</Badge></div>{detail && <p className="mt-2 text-xs leading-relaxed text-text-secondary">{detail}</p>}</div>; }
