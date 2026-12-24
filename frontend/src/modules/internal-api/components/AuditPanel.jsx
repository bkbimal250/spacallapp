import React, { useCallback, useEffect, useState } from 'react';
import { internalApiService } from '../services/internalApiService';
import { formatDate } from '../utils/format';
import { Button, Card, EmptyState, Field, Input, Select, TableWrap } from './ui';

const blank = { client_id: '', endpoint: '', status: '', date_from: '', date_to: '', min_duration_ms: '', request_id: '' };
export default function AuditPanel({ clients, notify }) {
    const [filters, setFilters] = useState(blank);
    const [appliedFilters, setAppliedFilters] = useState(blank);
    const [rows, setRows] = useState([]);
    const [security, setSecurity] = useState([]);
    const [cursor, setCursor] = useState(null);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState('');
    const load = useCallback(async (nextCursor, signal) => {
        setLoading(true); setError('');
        try {
            const params = Object.fromEntries(Object.entries(appliedFilters).filter(([, value]) => value));
            if (nextCursor) params.cursor = nextCursor;
            const response = await internalApiService.audit(params, signal ? { signal } : undefined);
            if (signal?.aborted) return;
            setRows(previous => nextCursor ? [...previous, ...(response.data.results || [])] : response.data.results || []);
            setSecurity(response.data.security || []); setCursor(response.data.next_cursor || null);
        } catch (requestError) {
            if (!signal?.aborted) { const message = requestError.response?.data?.error || 'Could not load audit records.'; setError(message); notify(message, 'error'); }
        } finally { if (!signal?.aborted) setLoading(false); }
    }, [appliedFilters, notify]);
    useEffect(() => { const controller = new AbortController(); load(null, controller.signal); return () => controller.abort(); }, [load]);
    const set = (key, value) => setFilters(previous => ({ ...previous, [key]: value }));
    return <div className="space-y-4">
        <Card title="Request history" description="The current contract returns up to 100 audit rows per page. Headers, request payloads, and response bodies are not exposed.">
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                <Field label="Client"><Select value={filters.client_id} onChange={event => set('client_id', event.target.value)}><option value="">All clients</option>{clients.map(client => <option key={client.client_id} value={client.client_id}>{client.name}</option>)}</Select></Field>
                <Field label="Endpoint"><Input value={filters.endpoint} onChange={event => set('endpoint', event.target.value)} placeholder="call-logs" /></Field>
                <Field label="HTTP status"><Input inputMode="numeric" value={filters.status} onChange={event => set('status', event.target.value)} placeholder="200" /></Field>
                <Field label="Minimum duration (ms)"><Input inputMode="numeric" value={filters.min_duration_ms} onChange={event => set('min_duration_ms', event.target.value)} /></Field>
                <Field label="From"><Input type="date" value={filters.date_from} onChange={event => set('date_from', event.target.value)} /></Field>
                <Field label="To"><Input type="date" value={filters.date_to} onChange={event => set('date_to', event.target.value)} /></Field>
                <Field label="Request ID"><Input value={filters.request_id} onChange={event => set('request_id', event.target.value)} /></Field>
                <div className="flex items-end"><Button disabled={loading} onClick={() => setAppliedFilters({ ...filters })}>{loading ? 'Loading…' : 'Apply filters'}</Button></div>
            </div>
            {error && <div role="alert" className="mt-3 rounded-lg bg-danger/10 p-3 text-sm text-danger">{error}</div>}
            <div className="mt-4">{rows.length ? <TableWrap><thead className="bg-background text-xs uppercase text-text-secondary"><tr><th className="p-3">Timestamp</th><th className="p-3">Client</th><th className="p-3">Endpoint</th><th className="p-3">Status</th><th className="p-3">Duration</th><th className="p-3">Request ID</th></tr></thead><tbody>{rows.map(row => <tr key={`${row.request_id}-${row.created_at}`} className="border-t border-border"><td className="whitespace-nowrap p-3">{formatDate(row.created_at)}</td><td className="p-3 font-mono text-xs">{row.client_id || 'Unknown'}</td><td className="p-3">{row.endpoint}</td><td className="p-3">{row.status}</td><td className="p-3">{row.duration_ms} ms</td><td className="p-3 font-mono text-xs">{row.request_id}</td></tr>)}</tbody></TableWrap> : !loading && <EmptyState title="No matching requests" detail="There are no audit rows for the current filters." />}</div>
            {cursor && <Button variant="quiet" className="mt-3" disabled={loading} onClick={() => load(cursor)}>Load more</Button>}
        </Card>
        <Card title="Security changes" description="Latest security actions, as returned by the audit endpoint (maximum 100).">
            {security.length ? <TableWrap><thead className="bg-background text-xs uppercase text-text-secondary"><tr><th className="p-3">Timestamp</th><th className="p-3">Actor ID</th><th className="p-3">Client</th><th className="p-3">Action</th><th className="p-3">Details</th></tr></thead><tbody>{security.map(row => <tr key={`${row.request_id}-${row.action}`} className="border-t border-border"><td className="p-3">{formatDate(row.created_at)}</td><td className="p-3 font-mono text-xs">{row.actor_id}</td><td className="p-3">{row.client_id || 'System'}</td><td className="p-3">{row.action}</td><td className="max-w-64 p-3 text-xs">{row.metadata?.reason || '—'}</td></tr>)}</tbody></TableWrap> : <EmptyState title="No security events reported" detail="The endpoint returned no security changes." />}
        </Card>
    </div>;
}
