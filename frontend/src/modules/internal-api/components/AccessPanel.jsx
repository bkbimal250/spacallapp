import React, { useMemo, useState } from 'react';
import { API_ENDPOINTS } from '../constants';
import { Badge, Card, EmptyState, Input, TableWrap } from './ui';

export default function AccessPanel({ clients, branches }) {
    const [query, setQuery] = useState('');
    const filtered = useMemo(() => clients.filter(client => `${client.name} ${client.client_id}`.toLowerCase().includes(query.toLowerCase())), [clients, query]);
    const branchNames = useMemo(() => new Map(branches.map(branch => [branch.id, branch.name])), [branches]);
    return <div className="space-y-4">
        <Card title="Access policy matrix" description="Read-only view of persisted policies. Edit and save policies under API clients." action={<Input className="mt-0 w-52" aria-label="Filter policy matrix" value={query} onChange={event => setQuery(event.target.value)} placeholder="Filter clients" />}>
            {filtered.length ? <TableWrap><thead className="bg-background text-xs uppercase text-text-secondary"><tr><th className="p-3">Client</th><th className="p-3">Branch access</th><th className="p-3">Endpoint scopes</th><th className="p-3">Limits & privacy</th></tr></thead><tbody>{filtered.map(client => <tr key={client.client_id} className="border-t border-border align-top"><td className="p-3"><strong>{client.name}</strong><p className="font-mono text-xs text-text-secondary">{client.client_id}</p><Badge tone={client.revoked_at ? 'bad' : client.active ? 'good' : 'neutral'}>{client.revoked_at ? 'Revoked' : client.active ? 'Active' : 'Disabled'}</Badge></td><td className="max-w-64 p-3 text-xs">{client.all_branches ? <Badge tone="warn">All branches</Badge> : client.branch_ids.length ? client.branch_ids.map(id => <span key={id} className="mb-1 mr-1 inline-block rounded bg-background px-2 py-1">{branchNames.get(id) || id}</span>) : <span className="text-text-secondary">No branch access</span>}</td><td className="max-w-80 p-3">{client.permissions.length ? <div className="flex flex-wrap gap-1">{client.permissions.map(permission => <span key={permission} className="rounded bg-background px-2 py-1 text-xs">{API_ENDPOINTS.find(item => item.id === permission)?.path || permission}</span>)}</div> : <span className="text-text-secondary">No endpoint scopes</span>}</td><td className="p-3 text-xs"><p>{client.rate_limit_per_minute}/min · page {client.max_page_size} · {client.max_date_range_days} day range</p><p className="mt-1">Phone: {client.phone_access}</p><p className="mt-1">IP allowlist: {client.ip_allowlist.length ? client.ip_allowlist.join(', ') : 'Any'}</p></td></tr>)}</tbody></TableWrap> : <EmptyState title="No policy records" detail="Client policies are unavailable or empty." />}
        </Card>
    </div>;
}
