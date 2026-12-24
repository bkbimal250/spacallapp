import React from 'react';
import { Badge, Card, EmptyState, Skeleton } from './ui';
import { formatDate, formatNumber } from '../utils/format';

function Metric({ label, value, note }) { return <div className="rounded-xl border border-border bg-card p-4"><p className="text-xs font-medium uppercase tracking-wide text-text-secondary">{label}</p><p className="mt-2 text-2xl font-semibold text-text-primary">{value}</p>{note && <p className="mt-1 text-xs text-text-secondary">{note}</p>}</div>; }

export default function OverviewPanel({ overview, recentAudit, loading }) {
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
        <Card title="Platform availability" description="The Company API reads call data directly from PostgreSQL.">
            <div className="grid gap-3 sm:grid-cols-2">
                <div className="flex items-center justify-between gap-3 rounded-lg bg-background p-3">
                    <span>PostgreSQL</span><Badge tone={overview?.postgresql === 'up' ? 'good' : 'neutral'}>
                        {overview?.postgresql === 'up' ? 'Connected' : 'Unavailable'}
                    </Badge>
                </div>
                <div className="flex items-center justify-between gap-3 rounded-lg bg-background p-3">
                    <span>Company API</span><Badge tone={overview?.api_enabled ? 'good' : 'neutral'}>
                        {overview ? (overview.api_enabled ? 'Enabled' : 'Disabled') : 'Unavailable'}
                    </Badge>
                </div>
            </div>
        </Card>
        <Card title="Recent API requests" description="Most recent audit rows reported by the management endpoint. Request bodies and authentication headers are not exposed.">
            {recentAudit.length ? <div className="space-y-2">{recentAudit.slice(0, 6).map(row => <div key={`${row.request_id}-${row.created_at}`} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border p-3"><div><p className="text-sm font-medium">{row.endpoint} <span className="font-mono text-xs text-text-secondary">{row.client_id || 'unknown client'}</span></p><p className="mt-1 text-xs text-text-secondary">{formatDate(row.created_at)} · {row.duration_ms} ms</p></div><Badge tone={row.status < 400 ? 'good' : 'bad'}>HTTP {row.status}</Badge></div>)}</div> : <EmptyState title="No recent request activity reported" detail="Audit rows may be empty or unavailable." />}
        </Card>
    </div>;
}
