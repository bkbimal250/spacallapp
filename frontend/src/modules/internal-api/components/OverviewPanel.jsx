import React from 'react';
import { Badge, Card, EmptyState, Skeleton } from './ui';
import { formatDate, formatNumber } from '../utils/format';

function Metric({ label, value, note }) { return <div className="rounded-xl border border-border bg-card p-4"><p className="text-xs font-medium uppercase tracking-wide text-text-secondary">{label}</p><p className="mt-2 text-2xl font-semibold text-text-primary">{value}</p>{note && <p className="mt-1 text-xs text-text-secondary">{note}</p>}</div>; }

export default function OverviewPanel({ overview, sync, recentAudit, loading }) {
    if (loading && !overview) return <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">{Array.from({ length: 8 }, (_, index) => <Skeleton key={index} />)}</div>;
    const disabled = overview ? overview.disabled_clients : null;
    return <div className="space-y-5">
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <Metric label="Total clients" value={formatNumber(overview?.clients)} />
            <Metric label="Active clients" value={formatNumber(overview?.active_clients)} />
            <Metric label="Disabled clients" value={formatNumber(disabled)} />
            <Metric label="Expired clients" value={formatNumber(overview?.expired_clients)} />
            <Metric label="Revoked clients" value={formatNumber(overview?.revoked_clients)} note="Permanent and audited" />
            <Metric label="Requests today" value={formatNumber(overview?.requests)} note="Audit-backed, current server day" />
            <Metric label="Successes today" value={formatNumber(overview?.successes)} />
            <Metric label="Failures today" value={formatNumber(overview?.failures)} />
            <Metric label="Average response" value={overview?.average_ms == null ? 'Not reported' : `${Math.round(overview.average_ms)} ms`} />
            <Metric label="P95 response" value={overview?.p95_ms == null ? 'Not reported' : `${Math.round(overview.p95_ms)} ms`} />
        </div>
        <div className="grid gap-4 xl:grid-cols-2">
            <Card title="Platform availability" description="Management API reports MongoDB and sync configuration independently.">
                <div className="grid gap-3 sm:grid-cols-2">
                    <div className="flex items-center justify-between gap-3 rounded-lg bg-background p-3"><span>MongoDB</span><Badge tone={sync?.mongodb === 'up' ? 'good' : sync?.mongodb === 'not_configured' ? 'warn' : 'bad'}>{sync ? ({ up: 'Connected', not_configured: 'Not configured', unreachable: 'Unreachable' }[sync.mongodb] || 'Unavailable') : 'Unavailable'}</Badge></div>
                    <div className="flex items-center justify-between gap-3 rounded-lg bg-background p-3"><span>Company API</span><Badge tone={sync?.api_enabled ? 'good' : sync ? 'warn' : 'neutral'}>{sync ? (sync.api_enabled ? 'Enabled' : 'Disabled') : 'Unavailable'}</Badge></div>
                    <div className="flex items-center justify-between gap-3 rounded-lg bg-background p-3"><span>Sync configured</span><Badge tone={sync?.configured ? 'good' : 'warn'}>{sync ? (sync.configured ? 'Enabled' : 'Disabled') : 'Unavailable'}</Badge></div>
                    <div className="flex items-center justify-between gap-3 rounded-lg bg-background p-3"><span>Journal capture</span><Badge tone={sync?.capture_enabled ? 'good' : 'warn'}>{sync ? (sync.capture_enabled ? 'Enabled' : 'Disabled') : 'Unavailable'}</Badge></div>
                    <div className="flex items-center justify-between gap-3 rounded-lg bg-background p-3"><span>Worker control</span><Badge tone={sync?.configured && sync?.capture_enabled && !sync?.paused ? 'neutral' : 'warn'}>{sync ? (sync.control_exists === false ? 'Not initialized' : sync.paused ? 'Paused' : sync.capture_enabled ? 'Unpaused' : 'Not active') : 'Unavailable'}</Badge></div>
                    <div className="flex items-center justify-between gap-3 rounded-lg bg-background p-3"><span>Pending journal events</span><strong>{formatNumber(sync?.pending_events)}</strong></div>
                    <div className="flex items-center justify-between gap-3 rounded-lg bg-background p-3"><span>Last journal sync</span><strong className="text-right text-xs">{formatDate(sync?.sync_state?.last_synced_at)}</strong></div>
                </div>
            </Card>
            <Card title="Aggregate readiness" description="Readiness is not asserted until snapshot and journal state are verified.">
                {!sync ? <EmptyState title="Synchronization status unavailable" detail="The management synchronization endpoint did not return status." /> : <div className="space-y-3">
                    <StatusLine label="Call log snapshot" status={sync.snapshot_state?.snapshot_complete_at ? 'Complete' : 'Unverified'} tone={sync.snapshot_state?.snapshot_complete_at ? 'good' : 'warn'} detail={sync.snapshot_state?.snapshot_complete_at ? formatDate(sync.snapshot_state.snapshot_complete_at) : 'No completed snapshot timestamp reported'} />
                    <StatusLine label="Journal replay" status={sync.sync_state?.last_synced_at ? 'Observed' : 'Unverified'} tone={sync.sync_state?.last_synced_at ? 'good' : 'warn'} detail={sync.sync_state?.last_synced_at ? formatDate(sync.sync_state.last_synced_at) : 'No successful replay timestamp reported'} />
                    <StatusLine label="Reconciliation" status={sync.reconcile_state ? 'Reported' : 'Unavailable'} tone={sync.reconcile_state ? 'neutral' : 'warn'} detail={sync.reconcile_state ? `${formatNumber(sync.reconcile_state.missing)} missing · ${formatNumber(sync.reconcile_state.stale)} stale` : 'No reconciliation status returned'} />
                    <StatusLine label="Aggregate readiness" status={sync.aggregate_readiness?.state || 'Unverified'} tone={sync.aggregate_readiness?.state === 'ready' ? 'good' : sync.aggregate_readiness?.state === 'not_ready' ? 'bad' : 'warn'} detail={sync.aggregate_readiness?.reason || 'Status was not returned'} />
                    <p className="pt-2 text-xs text-text-secondary">Readiness includes snapshot, journal, task heartbeat, and reconciliation state. It stays unverified when any of these signals is missing or stale.</p>
                </div>}
            </Card>
        </div>
        <Card title="Recent API requests" description="Most recent audit rows reported by the management endpoint. Request bodies and authentication headers are not exposed.">
            {recentAudit.length ? <div className="space-y-2">{recentAudit.slice(0, 6).map(row => <div key={`${row.request_id}-${row.created_at}`} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border p-3"><div><p className="text-sm font-medium">{row.endpoint} <span className="font-mono text-xs text-text-secondary">{row.client_id || 'unknown client'}</span></p><p className="mt-1 text-xs text-text-secondary">{formatDate(row.created_at)} · {row.duration_ms} ms</p></div><Badge tone={row.status < 400 ? 'good' : 'bad'}>HTTP {row.status}</Badge></div>)}</div> : <EmptyState title="No recent request activity reported" detail="Audit rows may be empty or unavailable." />}
        </Card>
    </div>;
}

function StatusLine({ label, status, tone, detail }) { return <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border p-3"><div><p className="text-sm font-medium">{label}</p><p className="mt-1 text-xs text-text-secondary">{detail}</p></div><Badge tone={tone}>{status}</Badge></div>; }
