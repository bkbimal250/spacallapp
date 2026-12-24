import React, { useMemo, useState } from 'react';
import { API_ENDPOINTS } from '../constants';
import { errorMessage, internalApiService } from '../services/internalApiService';
import { dateInputValue } from '../utils/format';
import { Badge, Button, Card, EmptyState, Field, Input, Select, TableWrap } from './ui';

const initialPolicy = (client = {}) => ({
    name: client.name || '', permissions: client.permissions || [], branch_ids: client.branch_ids || [], all_branches: client.all_branches || false,
    phone_access: client.phone_access || 'masked', ip_allowlist: client.ip_allowlist || [], rate_limit_per_minute: client.rate_limit_per_minute || 60,
    max_page_size: client.max_page_size || 100, max_date_range_days: client.max_date_range_days || 31, expires_at: dateInputValue(client.expires_at),
});

export default function ClientsPanel({ clients, branches, branchesTruncated, onChanged, notify }) {
    const [form, setForm] = useState(initialPolicy());
    const [editing, setEditing] = useState(null);
    const [issued, setIssued] = useState(null);
    const [busy, setBusy] = useState(false);
    const [search, setSearch] = useState('');
    const [branchSearch, setBranchSearch] = useState('');
    const visible = useMemo(() => clients.filter(client => `${client.name} ${client.client_id}`.toLowerCase().includes(search.toLowerCase())), [clients, search]);
    const choices = useMemo(() => branches.filter(branch => `${branch.name} ${branch.city || ''} ${branch.state || ''}`.toLowerCase().includes(branchSearch.toLowerCase())).slice(0, 200), [branches, branchSearch]);
    const update = (key, value) => setForm(current => ({ ...current, [key]: value }));
    const submit = async (event) => {
        event.preventDefault(); setBusy(true); setIssued(null);
        const payload = { ...form, expires_at: form.expires_at ? new Date(form.expires_at).toISOString() : null };
        try {
            if (editing) { await internalApiService.updateClient(editing.client_id, payload); notify('Client policy saved.'); }
            else { const response = await internalApiService.createClient(payload); setIssued(response.data); notify('Client created. Copy its credentials now.'); }
            setEditing(null); setForm(initialPolicy()); await onChanged();
        } catch (error) { notify(errorMessage(error, 'Could not save client.'), 'error'); }
        finally { setBusy(false); }
    };
    const startEdit = (client) => { setEditing(client); setForm(initialPolicy(client)); setIssued(null); };
    const sensitive = async (client, action, kind) => {
        const message = action === 'disable' ? `Disable ${client.name}? Requests will be rejected until enabled.` : action === 'enable' ? `Enable ${client.name}?` : action === 'revoke' ? `Permanently revoke ${client.name}? This action cannot be undone.` : `Rotate the ${kind} for ${client.name}? The current value stops working immediately.`;
        if (!window.confirm(message)) return;
        const reason = action === 'revoke' ? window.prompt('Optional revocation reason (max 240 characters):', '') : '';
        if (action === 'revoke' && reason === null) return;
        setBusy(true); setIssued(null);
        try {
            if (action === 'enable' || action === 'disable') await internalApiService.updateClient(client.client_id, { active: action === 'enable' });
            else if (action === 'revoke') await internalApiService.revoke(client.client_id, reason.trim());
            else { const response = await internalApiService.rotate(client.client_id, kind); setIssued({ client, ...response.data }); }
            notify(action === 'rotate' ? 'Credential rotated. Copy the new value now.' : action === 'revoke' ? 'Client permanently revoked.' : `Client ${action === 'enable' ? 'enabled' : 'disabled'}.`); await onChanged();
        } catch (error) { notify(errorMessage(error, 'Action failed.'), 'error'); }
        finally { setBusy(false); }
    };
    const copyCredentials = async () => { await navigator.clipboard.writeText(JSON.stringify({ client_id: issued.client?.client_id || issued.client_id, api_secret: issued.api_secret, encryption_key_base64: issued.encryption_key_base64, key_id: issued.key_id || issued.client?.key_id }, null, 2)); notify('Credentials copied to clipboard.'); };
    const togglePermission = (id) => update('permissions', form.permissions.includes(id) ? form.permissions.filter(value => value !== id) : [...form.permissions, id]);
    const toggleBranch = (id) => update('branch_ids', form.branch_ids.includes(id) ? form.branch_ids.filter(value => value !== id) : [...form.branch_ids, id]);

    return <div className="space-y-5">
        <Card title={editing ? `Edit ${editing.name}` : 'Register an API client'} description="Credentials are shown once after creation or rotation. Keep them in the client application’s server-side secret store.">
            <form onSubmit={submit} className="space-y-4">
                <div className="grid gap-3 sm:grid-cols-2"><Field label="Client / company name"><Input required maxLength={160} value={form.name} onChange={event => update('name', event.target.value)} placeholder="Reporting service" /></Field><Field label="Expires at" hint="Leave empty for no expiry"><Input type="datetime-local" value={form.expires_at} onChange={event => update('expires_at', event.target.value)} /></Field></div>
                <div><p className="mb-2 text-sm font-medium">Endpoint scopes</p><div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">{API_ENDPOINTS.map(endpoint => <label key={endpoint.id} className="flex min-h-10 items-center gap-2 rounded-lg border border-border px-3 text-sm"><input type="checkbox" checked={form.permissions.includes(endpoint.id)} onChange={() => togglePermission(endpoint.id)} />{endpoint.path}</label>)}</div></div>
                <div className="rounded-lg border border-border p-3"><label className="flex items-center gap-2 text-sm font-medium"><input type="checkbox" checked={form.all_branches} onChange={event => update('all_branches', event.target.checked)} />Grant access to all branches</label><p className="mt-1 text-xs text-text-secondary">Use only when the company is authorized for every branch. Otherwise choose explicit branches.</p>{!form.all_branches && <><Input value={branchSearch} onChange={event => setBranchSearch(event.target.value)} placeholder="Filter branches" /><div className="mt-2 grid max-h-48 gap-1 overflow-y-auto sm:grid-cols-2">{choices.map(branch => <label key={branch.id} className="flex gap-2 rounded px-2 py-1.5 text-sm hover:bg-background"><input type="checkbox" checked={form.branch_ids.includes(branch.id)} onChange={() => toggleBranch(branch.id)} />{branch.name}<span className="text-text-secondary">{branch.city}</span></label>)}</div><p className="mt-1 text-xs text-text-secondary">{form.branch_ids.length} selected · {branches.length ? `showing up to 200 of ${branches.length} choices` : 'branch choices unavailable'}{branchesTruncated ? ' · backend returned only the first 5000 branches; some choices may be missing' : ''}</p></>}</div>
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4"><Field label="Phone access"><Select value={form.phone_access} onChange={event => update('phone_access', event.target.value)}><option value="masked">Masked</option><option value="full">Full</option></Select></Field><Field label="Requests / minute"><Input type="number" min="1" max="10000" value={form.rate_limit_per_minute} onChange={event => update('rate_limit_per_minute', Number(event.target.value))} /></Field><Field label="Maximum page size"><Input type="number" min="1" max="366" value={form.max_page_size} onChange={event => update('max_page_size', Number(event.target.value))} /></Field><Field label="Maximum date range (days)"><Input type="number" min="1" max="366" value={form.max_date_range_days} onChange={event => update('max_date_range_days', Number(event.target.value))} /></Field></div>
                <Field label="IP allowlist (CIDR, comma separated)" hint="Leave blank to allow requests from any address"><Input value={form.ip_allowlist.join(', ')} onChange={event => update('ip_allowlist', event.target.value.split(',').map(item => item.trim()).filter(Boolean))} placeholder="203.0.113.10, 10.0.0.0/8" /></Field>
                <div className="flex flex-wrap gap-2"><Button disabled={busy}>{busy ? 'Saving…' : editing ? 'Save client policy' : 'Create client and issue credentials'}</Button>{editing && <Button type="button" variant="quiet" onClick={() => { setEditing(null); setForm(initialPolicy()); }}>Cancel edit</Button>}</div>
            </form>
        </Card>
        {issued && <Card title="New credentials — copy now" description="The API does not return these values again. They are kept only in this page’s temporary state until dismissed."><ol className="mb-3 list-inside list-decimal space-y-1 text-sm"><li>Save the secret and AES key in your company application’s server-side secret store.</li><li>Send X-Client-ID and X-API-Secret over HTTPS.</li><li>Decrypt encrypted responses with the AES key and documented AAD.</li></ol><div className="space-y-3"><pre className="overflow-x-auto whitespace-pre-wrap break-all rounded-lg bg-background p-3 text-xs">{JSON.stringify({ client_id: issued.client?.client_id || issued.client_id, api_secret: issued.api_secret || '[not returned]', encryption_key_base64: issued.encryption_key_base64 || '[not returned]', key_id: issued.key_id || issued.client?.key_id }, null, 2)}</pre><div className="flex flex-wrap gap-2"><Button onClick={copyCredentials}>Copy credentials</Button><Button variant="quiet" onClick={() => setIssued(null)}>Dismiss and clear</Button></div><p className="text-xs text-text-secondary">Integration snippets below the API tester use placeholders and do not contain these credentials.</p></div></Card>}
        <Card title="API clients" description="Disabled clients may be re-enabled. Revoked clients are permanent and must be replaced with a new client." action={<Input className="mt-0 w-52" aria-label="Search clients" value={search} onChange={event => setSearch(event.target.value)} placeholder="Search clients" />}>
            {visible.length ? <TableWrap><thead className="bg-background text-xs uppercase text-text-secondary"><tr><th className="p-3">Company / client</th><th className="p-3">Status</th><th className="p-3">Branch scope</th><th className="p-3">Endpoint scopes</th><th className="p-3">Actions</th></tr></thead><tbody>{visible.map(client => { const expired = client.expires_at && new Date(client.expires_at).getTime() <= Date.now(); const status = client.revoked_at ? 'Revoked' : !client.active ? 'Disabled' : expired ? 'Expired' : 'Active'; return <tr key={client.client_id} className="border-t border-border align-top"><td className="p-3"><p className="font-medium">{client.name}</p><p className="mt-1 font-mono text-xs text-text-secondary">{client.client_id}</p><p className="mt-1 text-xs text-text-secondary">Key {client.key_id || 'unverified'} · policy v{client.policy_version}</p></td><td className="p-3"><Badge tone={status === 'Active' ? 'good' : status === 'Expired' ? 'warn' : status === 'Revoked' ? 'bad' : 'neutral'}>{status}</Badge><p className="mt-1 text-xs text-text-secondary">{client.revoked_at ? `Revoked ${new Date(client.revoked_at).toLocaleDateString()}` : client.expires_at ? `Expires ${new Date(client.expires_at).toLocaleDateString()}` : 'No expiry'}</p></td><td className="p-3">{client.all_branches ? 'All branches' : `${client.branch_ids.length} branches`}</td><td className="p-3">{client.permissions.length} scopes</td><td className="p-3"><div className="flex flex-wrap gap-1">{!client.revoked_at && <><Button variant="quiet" onClick={() => startEdit(client)}>Edit</Button><Button variant="quiet" disabled={busy} onClick={() => sensitive(client, client.active ? 'disable' : 'enable')}>{client.active ? 'Disable' : 'Enable'}</Button><Button variant="quiet" disabled={busy} onClick={() => sensitive(client, 'rotate', 'secret')}>Rotate secret</Button><Button variant="quiet" disabled={busy} onClick={() => sensitive(client, 'rotate', 'key')}>Rotate key</Button><Button variant="danger" disabled={busy} onClick={() => sensitive(client, 'revoke')}>Revoke</Button></>}</div></td></tr>; })}</tbody></TableWrap> : <EmptyState title={clients.length ? 'No matching clients' : 'No API clients'} detail={clients.length ? 'Try another search.' : 'Create a client to define its branch and endpoint access.'} />}
        </Card>
    </div>;
}
