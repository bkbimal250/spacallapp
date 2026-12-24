import React, { useEffect, useMemo, useRef, useState } from 'react';
import { CONFIG } from '../../../app/config';
import { errorMessage } from '../services/internalApiService';
import { API_ENDPOINTS, DATE_PRESETS } from '../constants';
import { Badge, Button, Card, EmptyState, Field, Input, Select } from './ui';

const LOCATION_FIELDS = [
    ['country_id', 'Countries', 'country', null],
    ['state_id', 'States', 'state', 'country_id'],
    ['city_id', 'Cities', 'city', 'state_id'],
    ['area_id', 'Areas', 'area', 'city_id'],
    ['branch_id', 'Branches', 'name', 'area_id'],
];
const EMPTY_LOCATIONS = { country_id: [], state_id: [], city_id: [], area_id: [], branch_id: [] };
const ERROR_LABELS = {
    400: 'Invalid or unsupported request parameters.',
    401: 'The API client ID or secret was rejected. Check the credentials and client status.',
    403: 'This client does not have permission for the endpoint or requested data.',
    404: 'The endpoint is unavailable. Check the API feature flag and endpoint route.',
    429: 'The client has exceeded its request rate limit. Wait before retrying.',
    500: 'The API reported an internal server error.',
    503: 'The service is unavailable.',
};
const REASON_LABELS = {
    mongodb_not_configured: 'MongoDB is not configured on the API server.',
    mongodb_unreachable: 'MongoDB could not be reached. Check Atlas DNS, network access, credentials, and server selection logs.',
    mongodb_configuration_invalid: 'The MongoDB URI or client configuration is invalid. Check server configuration without sharing the URI.',
    mongodb_server_selection_timeout: 'No MongoDB server was selected before the timeout. Check Atlas SRV DNS, network access, and the Atlas IP access list.',
    mongodb_network_timeout: 'MongoDB connected but did not respond before the network timeout. Check connectivity and server load.',
    mongodb_connection_lost: 'The MongoDB connection was interrupted. Check Atlas availability and network stability.',
    mongodb_authentication_failed: 'MongoDB rejected the configured database credentials.',
    mongodb_authorization_failed: 'MongoDB credentials connected but lack permission for this operation or database.',
    mongodb_query_timeout: 'MongoDB could not finish this query before its execution limit.',
    mongodb_operation_failed: 'MongoDB rejected an operation. Check the sanitized server log for this request ID.',
    internal_api_configuration_incomplete: 'Internal API encryption or signing configuration is incomplete.',
    synchronization_disabled: 'Synchronization is disabled. Aggregate data is not served until sync is enabled and verified.',
    historical_snapshot_incomplete: 'MongoDB is missing a completed historical snapshot. Changing filters cannot resolve this. Check Synchronization for backfill progress.',
    worker_heartbeat_missing_or_stale: 'The synchronization worker heartbeat is missing or stale.',
    reconciliation_missing_or_stale: 'A recent reconciliation has not verified the MongoDB snapshot.',
    reconciliation_gaps: 'Reconciliation found source records missing or stale in MongoDB.',
    synchronization_event_retry_pending: 'The worker reported a synchronization event that is still failing.',
    journal_backlog: 'Journal replay is behind the configured synchronization window.',
    internal_api_operation_failed: 'The backend operation failed. Check the sanitized server error log for this request ID.',
    response_encryption_unavailable: 'The API could not encrypt this response. Check the server key configuration.',
};

const apiBase = () => new URL('/api/internal/v1/', new URL(CONFIG.API_BASE_URL || '/', window.location.origin)).toString();
const decode = value => {
    const normalized = String(value || '').replace(/-/g, '+').replace(/_/g, '/');
    return Uint8Array.from(atob(normalized.padEnd(Math.ceil(normalized.length / 4) * 4, '=')), character => character.charCodeAt(0));
};
const displayName = value => String(value || '').replaceAll('_', ' ').replace(/\b\w/g, letter => letter.toUpperCase());
const errorDetail = (status, body) => {
    const backend = body?.reason ? REASON_LABELS[body.reason] || displayName(body.reason) : body?.detail || body?.error;
    return `${ERROR_LABELS[status] || 'The request failed.'}${backend ? ` ${backend}` : ''}`;
};

export default function ApiTesterPanel({ clients = [], branches = [], branchesTruncated = false, apiEnabled, sync, onOpenSync }) {
    const [selectedClientId, setSelectedClientId] = useState('');
    const [clientId, setClientId] = useState('');
    const [secret, setSecret] = useState('');
    const [key, setKey] = useState('');
    const secretRef = useRef('');
    const keyRef = useRef('');
    const requestRef = useRef(null);
    const [showSecret, setShowSecret] = useState(false);
    const [showKey, setShowKey] = useState(false);
    const [endpointId, setEndpointId] = useState('call-logs');
    const [locations, setLocations] = useState(EMPTY_LOCATIONS);
    const [dateFilter, setDateFilter] = useState('today');
    const [dateFrom, setDateFrom] = useState('');
    const [dateTo, setDateTo] = useState('');
    const [callType, setCallType] = useState('');
    const [search, setSearch] = useState('');
    const [category, setCategory] = useState('');
    const [phone, setPhone] = useState('');
    const [pageSize, setPageSize] = useState('50');
    const [cursor, setCursor] = useState('');
    const [nextCursor, setNextCursor] = useState('');
    const [result, setResult] = useState(null);
    const [responseTab, setResponseTab] = useState('decrypted');
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState('');
    const [notice, setNotice] = useState('');
    const [lastCancelled, setLastCancelled] = useState(false);
    const [copied, setCopied] = useState('');

    useEffect(() => () => {
        requestRef.current?.abort();
        secretRef.current = '';
        keyRef.current = '';
    }, []);

    const selectedClient = useMemo(() => clients.find(item => item.client_id === selectedClientId) || null, [clients, selectedClientId]);
    const chosen = useMemo(() => API_ENDPOINTS.find(item => item.id === endpointId), [endpointId]);
    const allowedBranches = useMemo(() => {
        const scoped = selectedClient && !selectedClient.all_branches
            ? branches.filter(branch => selectedClient.branch_ids?.includes(branch.id))
            : branches;
        return scoped.filter(branch => !branch.is_deleted);
    }, [branches, selectedClient]);
    const locationOptions = useMemo(() => {
        const result = {};
        const ancestors = [];
        for (const [field, labelField] of [['country_id', 'country'], ['state_id', 'state'], ['city_id', 'city'], ['area_id', 'area'], ['branch_id', 'name']]) {
            const byId = new Map();
            for (const branch of allowedBranches) {
                const id = field === 'branch_id' ? branch.id : branch[field];
                const label = branch[labelField];
                if (!id || !label) continue;
                if (ancestors.some(key => !locations[key].includes(branch[key]))) continue;
                byId.set(id, { id, label: field === 'branch_id' && branch.city ? `${label} · ${branch.city}` : label });
            }
            if (locations[field].length) ancestors.push(field);
            result[field] = [...byId.values()].sort((a, b) => a.label.localeCompare(b.label));
        }
        return result;
    }, [allowedBranches, locations]);

    const selectClient = value => {
        setSelectedClientId(value);
        const client = clients.find(item => item.client_id === value);
        setClientId(client?.client_id || '');
        setSecret(''); secretRef.current = '';
        setKey(''); keyRef.current = '';
        setLocations(EMPTY_LOCATIONS);
        setPhone(''); setCursor(''); setNextCursor(''); setResult(null); setError('');
    };
    const changeEndpoint = value => { setEndpointId(value); setLocations(EMPTY_LOCATIONS); setCursor(''); setNextCursor(''); setResult(null); setError(''); };
    const updateLocation = (field, value) => {
        const descendants = { country_id: ['state_id', 'city_id', 'area_id', 'branch_id'], state_id: ['city_id', 'area_id', 'branch_id'], city_id: ['area_id', 'branch_id'], area_id: ['branch_id'] };
        setLocations(previous => ({ ...previous, [field]: value, ...Object.fromEntries((descendants[field] || []).map(child => [child, []])) }));
        setCursor(''); setNextCursor('');
    };
    const resetFilters = () => {
        setLocations(EMPTY_LOCATIONS); setDateFilter('today'); setDateFrom(''); setDateTo('');
        setCallType(''); setSearch(''); setCategory(''); setPhone(''); setPageSize('50'); setCursor(''); setNextCursor(''); setError(''); setNotice('');
    };
    const queryString = (pageCursor = cursor) => {
        const params = new URLSearchParams();
        for (const field of chosen.filters.locations || []) {
            const ids = [...new Set(locations[field])];
            if (ids.length) params.set(field, ids.join(','));
        }
        if (chosen.filters.callType && callType) params.set('call_type', callType);
        if (chosen.filters.phone && phone.trim()) params.set('phone_number', phone.trim());
        if (chosen.filters.search && search.trim()) params.set('search', search.trim());
        if (chosen.filters.category && category) params.set('category', category);
        if (chosen.filters.date) {
            if (dateFilter === 'custom') { params.set('date_from', dateFrom); params.set('date_to', dateTo); }
            else params.set('date_filter', dateFilter);
        }
        if (chosen.filters.pagination) { params.set('page_size', pageSize); if (pageCursor) params.set('cursor', pageCursor); }
        return params;
    };
    const validationError = () => {
        if (apiEnabled === false) return 'The Company API feature flag is disabled on this server. Enable it in the intended development environment before testing.';
        if (apiEnabled !== true) return 'Company API availability could not be verified. Refresh system status before testing.';
        if (!clientId.trim()) return 'Choose an existing client or enter its client ID.';
        if (!secretRef.current.trim()) return 'Enter the client API secret.';
        if (chosen.filters.phone && phone.trim() && !/^\+[1-9]\d{7,14}$/.test(phone.trim())) return 'Use international phone format, for example +919876543210.';
        if (chosen.filters.phoneRequired && !phone.trim()) return 'Enter an international phone number for this endpoint.';
        if (chosen.filters.phone && phone.trim() && selectedClient && selectedClient.phone_access !== 'full') return 'This client has masked phone access. Full phone access is required for number lookup.';
        if (chosen.filters.search && !search.trim()) return 'Enter a search term.';
        if (chosen.filters.date && dateFilter === 'custom' && (!dateFrom || !dateTo || dateFrom > dateTo)) return 'Choose a valid custom date range with both dates.';
        if (chosen.filters.pagination && (!Number.isInteger(Number(pageSize)) || Number(pageSize) < 1 || Number(pageSize) > Math.min(200, selectedClient?.max_page_size || 200))) return `Page size must be between 1 and ${Math.min(200, selectedClient?.max_page_size || 200)}.`;
        for (const field of chosen.filters.locations || []) if (locations[field].length > 50) return 'Select no more than 50 values for each location filter.';
        if (selectedClient && (!selectedClient.active || selectedClient.revoked_at || (selectedClient.expires_at && Date.parse(selectedClient.expires_at) <= Date.now()))) return 'The selected client is disabled, revoked, or expired.';
        if (selectedClient && !selectedClient.permissions?.includes(chosen.id)) return `This client is not scoped for ${chosen.id}. Select another client or update its endpoint permissions.`;
        return '';
    };

    const run = async (event, pageCursor = cursor) => {
        event?.preventDefault();
        const validation = validationError();
        if (validation) { setError(validation); return; }
        requestRef.current?.abort();
        const controller = new AbortController(); requestRef.current = controller;
        setBusy(true); setError(''); setNotice(''); setResult(null); setNextCursor(''); setLastCancelled(false);
        const url = new URL(chosen.path, apiBase()); url.search = queryString(pageCursor).toString();
        const started = performance.now();
        const requestedAt = new Date().toISOString();
        try {
            const response = await fetch(url, { method: chosen.methods, headers: { 'X-Client-ID': clientId.trim(), 'X-API-Secret': secretRef.current }, cache: 'no-store', redirect: 'error', signal: controller.signal });
            const duration = Math.round(performance.now() - started);
            const receivedAt = new Date().toISOString();
            const rawText = await response.text();
            let envelope;
            try { envelope = JSON.parse(rawText); } catch { envelope = { error: rawText || 'The server returned an empty response.' }; }
            let body = envelope;
            let decryptError = '';
            envelope = envelope && typeof envelope === 'object' ? envelope : { data: envelope };
            if (envelope.encrypted === true) {
                body = null;
                if (!keyRef.current) decryptError = 'Enter the client encryption key to decrypt the response. The encrypted envelope is still available.';
                else {
                    try {
                        const aad = new TextEncoder().encode(`1:${clientId.trim()}:${envelope.key_id}:${envelope.request_id}:${response.status}`);
                        const cryptoKey = await crypto.subtle.importKey('raw', decode(keyRef.current), { name: 'AES-GCM' }, false, ['decrypt']);
                        const bytes = new Uint8Array([...decode(envelope.ciphertext), ...decode(envelope.tag)]);
                        const plaintext = await crypto.subtle.decrypt({ name: 'AES-GCM', iv: decode(envelope.nonce), additionalData: aad, tagLength: 128 }, cryptoKey, bytes);
                        body = JSON.parse(new TextDecoder().decode(plaintext));
                    } catch {
                        decryptError = 'Could not decrypt the response. Verify this client’s current encryption key.';
                    }
                }
            }
            if (controller.signal.aborted) return;
            const headers = { 'content-type': response.headers.get('content-type') || 'not reported', 'cache-control': response.headers.get('cache-control') || 'not reported', 'x-request-id': response.headers.get('x-request-id') || envelope.request_id || 'not reported' };
            const responseResult = { status: response.status, duration, body, envelope, rawText, bytes: new TextEncoder().encode(rawText).byteLength, url: url.toString(), method: chosen.methods, encrypted: envelope.encrypted === true, decryptError, headers, requestedAt, receivedAt };
            setResult(responseResult);
            setNextCursor(body?.pagination?.next_cursor || '');
            setCursor(body?.pagination?.next_cursor || '');
            if (response.status >= 400) setError(errorDetail(response.status, body || envelope));
            setResponseTab(body ? 'decrypted' : 'encrypted');
        } catch (requestError) {
            if (!controller.signal.aborted) setError(requestError instanceof TypeError ? 'The browser could not read a response. Check DevTools Network for an OPTIONS preflight failure, redirect, or connection error.' : requestError.message || errorMessage(requestError, 'The request failed before a response was received.'));
        } finally {
            if (requestRef.current === controller) {
                requestRef.current = null;
                setBusy(false);
            }
        }
    };

    const cancel = () => { if (requestRef.current) { requestRef.current.abort(); requestRef.current = null; setBusy(false); setLastCancelled(true); setNotice('Request cancelled.'); } };
    const copy = async (value, label) => { await navigator.clipboard.writeText(value); setCopied(label); window.setTimeout(() => setCopied(''), 1600); };
    const currentJson = result ? JSON.stringify(responseTab === 'encrypted' ? result.envelope : result.body, null, 2) : '';
    const preview = new URL(chosen.path, apiBase());
    preview.search = queryString().toString();
    const command = url => "curl -X GET -H 'X-Client-ID: CLIENT_ID' -H 'X-API-Secret: API_SECRET' '" + url + "'";
    const curl = result ? command(result.url) : '';
    const missingSnapshot = sync?.mongodb === 'up' && sync.snapshot_state === null && chosen.id !== 'health';
    const scopeDenied = selectedClient && !selectedClient.permissions?.includes(chosen.id);
    const apiBlocked = apiEnabled !== true;

    return <section className="space-y-4" aria-label="API Explorer">
        <div className="flex flex-wrap items-center justify-between gap-3">
            <div><p className="text-xs font-semibold uppercase tracking-[0.15em] text-primary">Company API</p><h2 className="mt-1 text-xl font-semibold text-text-primary">API Explorer</h2><p className="mt-1 text-sm text-text-secondary">Send a real authenticated request and inspect the encrypted or decrypted response.</p></div>
            <Badge tone={selectedClient?.active && !selectedClient.revoked_at ? 'good' : selectedClient ? 'bad' : 'neutral'}>{selectedClient ? (selectedClient.revoked_at ? 'Client revoked' : selectedClient.active ? 'Client active' : 'Client disabled') : 'Select a client'}</Badge>
        </div>
        {apiBlocked && <div role="status" className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-sm text-amber-950 dark:text-amber-200"><p className="font-semibold">{apiEnabled === false ? 'Company API is disabled' : 'Company API status is unavailable'}</p><p className="mt-1">{apiEnabled === false ? 'The backend returns 404 before checking client credentials or MongoDB. MongoDB being connected does not enable the Company API.' : 'Refresh system status to verify the server feature flag before sending a request.'}</p></div>}
        {!apiBlocked && missingSnapshot && <div role="status" className="rounded-lg border border-amber-500/40 bg-amber-50 p-3 text-sm text-amber-950 dark:bg-amber-950 dark:text-amber-100">
            <strong>Call data is not ready.</strong> MongoDB is connected, but no historical snapshot was reported.
            {sync.control_exists === false && ' Journal capture has not been initialized.'}
            {onOpenSync && <button type="button" className="ml-2 font-semibold underline" onClick={onOpenSync}>View synchronization</button>}
        </div>}
        <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,0.95fr)_minmax(0,1.05fr)]">
            <Card title="Request" description="Credentials remain in page memory. They are sent only in request headers and cleared when you leave this tab." className="min-w-0">
                <form onChange={event => {
                    if (!event.target.closest('[aria-label="Authentication"]') && !event.target.getAttribute('aria-label')?.startsWith('Search ') && event.target.name !== 'cursor') {
                        setCursor(''); setNextCursor('');
                    }
                }} onSubmit={run} className="space-y-4">
                    <section className="rounded-xl border border-border bg-background/70 p-3 sm:p-4" aria-label="Authentication">
                        <div className="mb-3 flex items-center justify-between gap-2"><div><h3 className="text-sm font-semibold">Authentication</h3><p className="mt-0.5 text-xs text-text-secondary">Client secret and encryption key are never retrieved from the server.</p></div><Badge tone="neutral">Header auth</Badge></div>
                        <div className="grid gap-3 sm:grid-cols-2">
                            <Field label="Existing API client"><Select value={selectedClientId} onChange={event => selectClient(event.target.value)}><option value="">Choose a client…</option>{clients.map(client => <option key={client.client_id} value={client.client_id}>{client.name} · {client.client_id}</option>)}</Select></Field>
                            <Field label="Client ID"><Input autoComplete="off" value={clientId} onChange={event => setClientId(event.target.value)} placeholder="mc_…" /></Field>
                            <Field label="API secret"><div className="relative"><Input className="pr-16" type={showSecret ? 'text' : 'password'} autoComplete="off" value={secret} onChange={event => { secretRef.current = event.target.value; setSecret(event.target.value); }} placeholder="Enter client secret" /><button type="button" aria-label={showSecret ? 'Hide secret visibility' : 'Show secret visibility'} onClick={() => setShowSecret(value => !value)} className="absolute right-2 top-3 rounded px-2 py-1 text-xs font-semibold text-primary">{showSecret ? 'Hide' : 'Show'}</button></div></Field>
                            <Field label="Encryption key (base64)"><div className="relative"><Input className="pr-16" type={showKey ? 'text' : 'password'} autoComplete="off" value={key} onChange={event => { keyRef.current = event.target.value; setKey(event.target.value); }} placeholder="Base64 AES-256 key" /><button type="button" aria-label={showKey ? 'Hide key visibility' : 'Show key visibility'} onClick={() => setShowKey(value => !value)} className="absolute right-2 top-3 rounded px-2 py-1 text-xs font-semibold text-primary">{showKey ? 'Hide' : 'Show'}</button></div></Field>
                        </div>
                        {selectedClient && <p className="mt-2 text-xs text-text-secondary">{selectedClient.all_branches ? 'Authorized for all branches' : `${selectedClient.branch_ids?.length || 0} authorized branches`} · {selectedClient.phone_access === 'full' ? 'full phone access' : 'masked phone access'} · {selectedClient.permissions?.length || 0} endpoint scopes</p>}
                    </section>

                    <div className="rounded-xl border border-border p-3 sm:p-4">
                        <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-end"><Field label="Endpoint"><Select value={endpointId} onChange={event => changeEndpoint(event.target.value)}>{API_ENDPOINTS.map(item => <option key={item.id} value={item.id}>{item.methods} · {item.path}</option>)}</Select></Field><Badge>{chosen.methods}</Badge></div>
                        <div className="mt-2 overflow-hidden rounded-lg bg-slate-950 px-3 py-2.5 text-xs text-slate-100 dark:bg-black"><p className="font-mono"><span className="mr-2 rounded bg-emerald-500/20 px-1.5 py-0.5 font-bold text-emerald-300">{chosen.methods}</span>{new URL(chosen.path, apiBase()).toString()}</p><p className="mt-2 text-slate-300">{chosen.description}</p></div>
                        {scopeDenied && <p role="alert" className="mt-2 rounded-lg border border-amber-500/30 bg-amber-500/10 p-2.5 text-sm text-amber-950 dark:text-amber-200">Client is missing the <code>{chosen.id}</code> endpoint scope. This request will not be sent.</p>}
                    </div>

                    {chosen.filters.locations?.length > 0 && <section className="rounded-xl border border-border p-3 sm:p-4"><div className="mb-3 flex flex-wrap items-center justify-between gap-2"><div><h3 className="text-sm font-semibold">Location filters</h3><p className="mt-0.5 text-xs text-text-secondary">Choose a branch directly or narrow the list by location. Leave blank for all authorized branches.</p></div><Badge tone="neutral">Multi-select</Badge></div><div className="grid gap-3 sm:grid-cols-2">{LOCATION_FIELDS.filter(([field]) => chosen.filters.locations.includes(field)).map(([field, label]) =>
                            <SearchMultiSelect key={endpointId + field} label={label} options={locationOptions[field]}
                                values={locations[field]} onChange={value => updateLocation(field, value)}
                                emptyText={allowedBranches.length ? 'No matching ' + label.toLowerCase() + ' available' : 'No authorized branches available'} />)}</div>{branchesTruncated && selectedClient?.all_branches && <p className="mt-2 text-xs text-amber-900 dark:text-amber-200">The management endpoint returned the first 5,000 branches. Results beyond that are not selectable here.</p>}</section>}

                    {chosen.filters.date && <section className="rounded-xl border border-border p-3 sm:p-4"><div className="grid gap-3 sm:grid-cols-2"><Field label="Date range"><Select value={dateFilter} onChange={event => setDateFilter(event.target.value)}>{DATE_PRESETS.map(value => <option key={value} value={value}>{displayName(value)}</option>)}</Select></Field>{dateFilter === 'custom' ? <div className="grid grid-cols-2 gap-2"><Field label="From"><Input type="date" value={dateFrom} onChange={event => setDateFrom(event.target.value)} /></Field><Field label="To"><Input type="date" value={dateTo} onChange={event => setDateTo(event.target.value)} /></Field></div> : <div className="flex items-end pb-2 text-xs text-text-secondary">Dates are interpreted as UTC reporting days.</div>}</div></section>}

                    <div className="grid gap-3 sm:grid-cols-2">
                        {chosen.filters.callType && <Field label="Call type"><Select value={callType} onChange={event => setCallType(event.target.value)}><option value="">Any call type</option><option value="incoming">Incoming</option><option value="outgoing">Outgoing</option><option value="missed">Missed</option><option value="rejected">Rejected</option></Select></Field>}
                        {chosen.filters.phone && <Field label={chosen.filters.phoneRequired ? 'Phone number (required)' : 'Phone number'} hint={(!selectedClient || selectedClient.phone_access === 'full') ? 'International format with country code, for example +919876543210.' : 'This client has masked phone access; choose a full-access client to use phone lookup.'}><Input value={phone} disabled={Boolean(selectedClient && selectedClient.phone_access !== 'full')} onChange={event => setPhone(event.target.value)} placeholder="+919876543210" inputMode="tel" /></Field>}
                        {chosen.filters.search && <Field label="Search term (required)"><Input value={search} onChange={event => setSearch(event.target.value)} placeholder="Name or international phone prefix" /></Field>}
                        {chosen.filters.category && <Field label="Search category"><Select value={category} onChange={event => setCategory(event.target.value)}><option value="">All preview categories</option>{['call_logs', 'branches', 'countries', 'states', 'cities', 'areas'].map(value => <option key={value} value={value}>{displayName(value)}</option>)}</Select></Field>}
                    </div>
                    {chosen.filters.pagination && <details className="rounded-xl border border-border bg-background/60 p-3"><summary className="cursor-pointer select-none text-sm font-semibold">Advanced pagination</summary><div className="mt-3 grid gap-3 sm:grid-cols-2"><Field label="Page size"><Input type="number" min="1" max={Math.min(200, selectedClient?.max_page_size || 200)} value={pageSize} onChange={event => setPageSize(event.target.value)} /></Field><Field label="Signed cursor" hint="Opaque and bound to the current filters. Leave blank for the first page."><Input name="cursor" value={cursor} onChange={event => setCursor(event.target.value)} placeholder="Loaded from the last response" /></Field></div></details>}

                    {error && <div role="alert" className="rounded-lg border border-danger/30 bg-danger/10 p-3 text-sm font-medium text-danger"><p>{error}</p>{result?.headers?.['x-request-id'] && <p className="mt-1 text-xs font-normal">Request ID: <code>{result.headers['x-request-id']}</code></p>}</div>}
                    {notice && <p role="status" className="rounded-lg border border-border bg-background p-2.5 text-sm text-text-secondary">{notice}</p>}
                    <div className="flex flex-wrap items-center gap-2 border-t border-border pt-3"><Button disabled={busy || Boolean(scopeDenied) || apiBlocked}>{busy ? 'Sending request…' : 'Send request'}</Button>{busy && <Button type="button" variant="danger" onClick={cancel}>Cancel request</Button>}<Button type="button" variant="quiet" disabled={busy} onClick={resetFilters}>Reset filters</Button>{nextCursor && <Button type="button" variant="quiet" disabled={busy || apiBlocked} onClick={() => { setCursor(nextCursor); run(null, nextCursor); }}>Next page</Button>}</div>
                </form>
            </Card>

            <Card title="Response" description="Responses are shown exactly as returned. Authenticated response envelopes are decrypted only in page memory." className="min-w-0">
                {busy ? <div className="space-y-3" role="status" aria-live="polite"><div className="h-10 animate-pulse rounded-lg bg-background" /><div className="h-72 animate-pulse rounded-lg bg-background" /><p className="text-sm text-text-secondary">Waiting for API response…</p></div> : !result ? <EmptyState title={lastCancelled ? 'Request cancelled' : 'No response yet'} detail={lastCancelled ? 'The in-flight request was aborted.' : 'Send a request to view its status, timing, headers, and JSON response.'} /> : <div className="space-y-3">
                    <div className="grid grid-cols-2 gap-2 sm:grid-cols-4"><ResponseMetric label="HTTP status" value={`HTTP ${result.status}`} tone={result.status < 400 ? 'good' : 'bad'} /><ResponseMetric label="Duration" value={`${result.duration} ms`} /><ResponseMetric label="Response size" value={formatBytes(result.bytes)} /><ResponseMetric label="Received" value={new Date(result.receivedAt).toLocaleTimeString()} /></div>
                    <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border bg-background px-3 py-2"><div className="flex flex-wrap gap-1" role="tablist" aria-label="Response views">{[['decrypted', 'Decrypted'], ['encrypted', 'Encrypted'], ['headers', 'Headers'], ['request', 'Request']].map(([id, label]) => <button type="button" role="tab" aria-selected={responseTab === id} key={id} onClick={() => setResponseTab(id)} className={`rounded-md px-2.5 py-1.5 text-xs font-semibold ${responseTab === id ? 'bg-card text-text-primary shadow-sm' : 'text-text-secondary hover:text-text-primary'}`}>{label}</button>)}</div><div className="flex gap-2"><Button type="button" variant="quiet" className="min-h-8 px-2 text-xs" disabled={!result.body && responseTab !== 'encrypted'} onClick={() => copy(currentJson, 'json')}>{copied === 'json' ? 'Copied JSON' : 'Copy JSON'}</Button><Button type="button" variant="quiet" className="min-h-8 px-2 text-xs" onClick={() => copy(curl, 'curl')}>{copied === 'curl' ? 'Copied cURL' : 'Copy cURL'}</Button></div></div>
                    {result.decryptError && <p role="status" className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-sm text-amber-950 dark:text-amber-200">{result.decryptError}</p>}
                    <div className="min-h-[22rem] overflow-hidden rounded-lg border border-slate-700 bg-slate-950 dark:bg-black">
                        {responseTab === 'headers' ? <HeadersView headers={result.headers} /> : responseTab === 'request' ? <RequestView result={result} /> : <pre aria-label={`${responseTab} response JSON`} className="max-h-[34rem] min-h-[22rem] overflow-auto p-4 text-xs leading-6 text-slate-100">{highlightJson(responseTab === 'encrypted' ? result.envelope : result.body)}</pre>}
                    </div>
                    {nextCursor && <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 text-sm"><div><p className="font-semibold text-emerald-950 dark:text-emerald-200">Next page available</p><p className="mt-0.5 text-xs text-emerald-900 dark:text-emerald-300">Uses the signed cursor returned by this response.</p></div><Button type="button" disabled={apiBlocked} onClick={() => { setCursor(nextCursor); run(null, nextCursor); }}>Fetch next page</Button></div>}
                </div>}
            </Card>
        </div>
        <Card title="Request example" description="Uses your current filters and placeholder credentials.">
            <div className="flex flex-wrap items-center justify-between gap-3">
                <code className="min-w-0 break-all text-xs text-text-primary">GET {preview.origin}{preview.pathname}</code>
                <Button type="button" variant="quiet" onClick={() => copy(command(preview.href), 'example')}>
                    {copied === 'example' ? 'Copied' : 'Copy current cURL'}
                </Button>
            </div>
            <div className="mt-2 flex flex-wrap gap-2">
                {[...preview.searchParams].map(([name, value]) => {
                    const location = LOCATION_FIELDS.find(([field]) => field === name);
                    return <Badge key={name}>{location ? location[1] + ' · ' + locations[name].length :
                        ['cursor', 'phone_number', 'search'].includes(name) ? displayName(name) : displayName(name) + ' · ' + displayName(value)}</Badge>;
                })}
            </div>
            <details className="mt-3 text-xs text-text-secondary">
                <summary className="cursor-pointer font-medium">View full request URL</summary>
                <code className="mt-2 block max-h-32 overflow-auto break-all rounded-lg bg-background p-3">{preview.href}</code>
            </details>
        </Card>
    </section>;
}

function SearchMultiSelect({ label, options, values, onChange, emptyText }) {
    const [query, setQuery] = useState('');
    const [open, setOpen] = useState(false);
    const input = useRef(null);
    const selected = options.filter(option => values.includes(option.id));
    const matches = options.filter(option => option.label.toLowerCase().includes(query.trim().toLowerCase()));
    const close = () => { setOpen(false); setQuery(''); };
    const toggle = id => onChange(values.includes(id) ? values.filter(value => value !== id) : [...values, id]);

    return <div className="min-w-0 self-start" onBlur={event => {
        if (!event.currentTarget.contains(event.relatedTarget)) close();
    }} onKeyDown={event => {
        if (event.key === 'Escape') { input.current.focus(); close(); }
    }}>
        <label className="block text-sm font-medium text-text-primary" htmlFor={'filter-' + label}>{label}</label>
        <div className="relative">
            <input ref={input} id={'filter-' + label} aria-label={'Search ' + label} autoComplete="off"
                className="mt-1 min-h-10 w-full rounded-lg border border-border bg-card pl-3 pr-10 text-sm text-text-primary"
                placeholder={'Search ' + label.toLowerCase() + '…'} value={query}
                onClick={() => setOpen(true)} onFocus={() => setOpen(true)}
                onChange={event => { setQuery(event.target.value); setOpen(true); }}
                onKeyDown={event => {
                    if (event.key === 'Enter') {
                        event.preventDefault();
                        if (open && matches.length) toggle(matches[0].id);
                        setOpen(true);
                    }
                }} />
            <button type="button" aria-label={'Toggle ' + label} aria-expanded={open}
                className="absolute inset-y-0 right-0 w-10 text-text-primary" onClick={() => {
                    if (open) close();
                    else { input.current.focus(); setOpen(true); }
                }}>{open ? '▴' : '▾'}</button>
        </div>
        {open && <div role="group" aria-label={label + ' options'} className="mt-1 max-h-48 overflow-y-auto rounded-lg border border-border bg-card p-1 shadow-md">
            {matches.slice(0, 80).map(option => <label key={option.id} onMouseDown={event => event.preventDefault()}
                className="flex min-h-10 cursor-pointer items-center gap-2 rounded-md px-2 text-sm text-text-primary hover:bg-background">
                <input type="checkbox" className="size-4 shrink-0 accent-primary" checked={values.includes(option.id)} onChange={() => toggle(option.id)} />
                <span className="break-words">{option.label}</span>
            </label>)}
            {!matches.length && <p className="p-2 text-xs text-text-secondary">{options.length ? 'No matches. Try another search.' : emptyText}</p>}
            {matches.length > 80 && <p className="p-2 text-xs text-text-secondary">Showing 80 results. Type to narrow the list.</p>}
            <button type="button" className="w-full rounded bg-background p-2 text-sm font-medium text-text-primary" onClick={close}>Done</button>
        </div>}
        {selected.length > 0 && <div className="mt-2 flex flex-wrap gap-1">
            {selected.map(option => <button key={option.id} type="button" aria-label={'Remove ' + option.label}
                className="max-w-full break-words rounded-md border border-border bg-background px-2 py-1 text-xs text-text-primary"
                onClick={() => toggle(option.id)}>{option.label} ×</button>)}
            <button type="button" className="px-2 text-xs text-text-secondary underline" onClick={() => onChange([])}>Clear all</button>
        </div>}
    </div>;
}

function ResponseMetric({ label, value, tone }) { return <div className="min-w-0 rounded-lg border border-border bg-background p-2.5"><p className="text-[10px] font-semibold uppercase tracking-wide text-text-secondary">{label}</p><p className="mt-1 truncate text-sm font-semibold text-text-primary">{tone ? <Badge tone={tone}>{value}</Badge> : value}</p></div>; }
function HeadersView({ headers }) { return <dl className="space-y-2 p-4 text-xs">{Object.entries(headers).map(([name, value]) => <div key={name} className="grid gap-1 border-b border-slate-800 pb-2 sm:grid-cols-[10rem_1fr]"><dt className="font-semibold text-sky-300">{name}</dt><dd className="break-all text-slate-100">{value}</dd></div>)}<div className="grid gap-1 border-b border-slate-800 pb-2 sm:grid-cols-[10rem_1fr]"><dt className="font-semibold text-sky-300">X-Client-ID</dt><dd className="break-all text-slate-100">Sent (client ID shown in Request details)</dd></div><div className="grid gap-1 sm:grid-cols-[10rem_1fr]"><dt className="font-semibold text-sky-300">X-API-Secret</dt><dd className="text-slate-100">•••••••• (redacted)</dd></div></dl>; }
function RequestView({ result }) { return <dl className="space-y-3 p-4 text-xs"><Detail label="Method">{result.method}</Detail><Detail label="URL">{result.url}</Detail><Detail label="Request ID">{result.headers?.['x-request-id'] || 'Not reported'}</Detail><Detail label="Request timestamp">{new Date(result.requestedAt).toLocaleString()}</Detail><Detail label="Response timestamp">{new Date(result.receivedAt).toLocaleString()}</Detail><Detail label="Execution time">{result.duration} ms</Detail><Detail label="Authentication headers">X-Client-ID: selected · X-API-Secret: redacted</Detail><Detail label="Response encryption">{result.encrypted ? 'AES-256-GCM envelope' : 'No encrypted envelope reported'}</Detail></dl>; }
function Detail({ label, children }) { return <div className="grid gap-1 border-b border-slate-800 pb-2 sm:grid-cols-[10rem_1fr]"><dt className="font-semibold text-sky-300">{label}</dt><dd className="break-all text-slate-100">{children}</dd></div>; }
function formatBytes(value) { if (value < 1024) return `${value} B`; return `${(value / 1024).toFixed(1)} KB`; }
function highlightJson(value) {
    const text = typeof value === 'string' ? value : JSON.stringify(value, null, 2) ?? 'null';
    const tokens = text.split(/("(?:\\.|[^"\\])*"\s*:|"(?:\\.|[^"\\])*"|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|\btrue\b|\bfalse\b|\bnull\b)/g);
    return tokens.map((token, index) => {
        let color = 'text-slate-100';
        if (/^".*"\s*:$/.test(token)) color = 'text-sky-300';
        else if (/^"/.test(token)) color = 'text-emerald-300';
        else if (/^-?\d/.test(token)) color = 'text-amber-300';
        else if (/^(true|false|null)$/.test(token)) color = 'text-fuchsia-300';
        return <span key={index} className={color}>{token}</span>;
    });
}
