import { createCipheriv, randomBytes } from 'node:crypto';
import { Buffer } from 'node:buffer';
import { expect, test } from '@playwright/test';

const clientId = 'mc_browser_test';
const branchId = '00000000-0000-0000-0000-000000000001';
const client = { client_id: clientId, name: 'Browser test company', active: true, revoked_at: null, expires_at: null, permissions: ['call-logs'], all_branches: false, branch_ids: [branchId], phone_access: 'masked', ip_allowlist: [], rate_limit_per_minute: 60, max_page_size: 50, max_date_range_days: 31, key_id: 'key-browser-test', policy_version: 1, created_at: '2026-01-01T00:00:00Z' };
const overview = { clients: 1, active_clients: 1, disabled_clients: 0, revoked_clients: 0, requests: 0, successes: 0, failures: 0, average_ms: 0, p95_ms: 0 };
const sync = { api_enabled: true, configured: false, capture_enabled: false, paused: true, pending_events: 0, sync_lag_seconds: 0, failed_event_count: 0, failed_events: [], mongodb: 'down', snapshot_state: null, sync_state: null, reconcile_state: null, worker_heartbeat: null, aggregate_readiness: { state: 'not_ready', reason: 'synchronization_disabled_or_paused' } };

async function encryptedEnvelope(status, requestId) {
    const key = Buffer.alloc(32, 17);
    const nonce = randomBytes(12);
    const keyId = 'key-browser-test';
    const aad = Buffer.from(`1:${clientId}:${keyId}:${requestId}:${status}`);
    const cipher = createCipheriv('aes-256-gcm', key, nonce);
    cipher.setAAD(aad);
    const ciphertext = Buffer.concat([cipher.update(JSON.stringify({ success: true, data: [{ phone_number: '•••3210' }], pagination: { next_cursor: 'signed-test-cursor', has_more: true } })), cipher.final()]);
    return { encryptionKey: key.toString('base64'), envelope: { version: '1', encrypted: true, algorithm: 'AES-256-GCM', key_id: keyId, request_id: requestId, nonce: nonce.toString('base64'), ciphertext: ciphertext.toString('base64'), tag: cipher.getAuthTag().toString('base64') } };
}

test('management tabs, client onboarding, authenticated API request and encrypted response', async ({ page }) => {
    let clients = [];
    let createPayload;
    const responseFixture = await encryptedEnvelope(200, 'request-browser-1');
    const managementUrls = [];
    await page.route('**/api/admin/internal-api/**', async route => {
        const request = route.request();
        const url = new URL(request.url());
        managementUrls.push(url.pathname);
        if (url.pathname.endsWith('/overview/')) return route.fulfill({ json: { ...overview, clients: clients.length, active_clients: clients.filter(item => item.active && !item.revoked_at).length } });
        if (url.pathname.endsWith('/clients/') && request.method() === 'GET') return route.fulfill({ json: { results: clients } });
        if (url.pathname.endsWith('/clients/') && request.method() === 'POST') {
            createPayload = request.postDataJSON();
            clients = [{ ...client, name: createPayload.name, permissions: createPayload.permissions, branch_ids: createPayload.branch_ids }];
            return route.fulfill({ status: 201, json: { client: clients[0], api_secret: 'secret-browser-test', encryption_key_base64: responseFixture.encryptionKey, key_id: clients[0].key_id } });
        }
        if (url.pathname.endsWith('/branch-choices/')) return route.fulfill({ json: { results: [{ id: branchId, name: 'Local test branch', country_id: 'test', state_id: 'test-state', city_id: 'test-city', area_id: '', country: 'Test', state: 'Test', city: 'Test', area: '' }], has_more: false } });
        if (url.pathname.endsWith('/synchronization/')) return route.fulfill({ json: sync });
        if (url.pathname.endsWith('/audit/')) return route.fulfill({ json: { results: [], security: [], next_cursor: null } });
        return route.fulfill({ status: 404, json: { detail: 'Unexpected management route' } });
    });
    await page.route('**/api/internal/v1/call-logs/**', async route => {
        expect(route.request().headers()['x-client-id']).toBe(clientId);
        expect(route.request().headers()['x-api-secret']).toBe('secret-browser-test');
        expect(route.request().url()).not.toContain('secret-browser-test');
        expect(new URL(route.request().url()).searchParams.get('branch_id')).toBe(branchId);
        return route.fulfill({ status: 200, json: responseFixture.envelope });
    });

    await page.goto('/tests/browser/dashboard.html');
    await expect(page.getByText('Total clients')).toBeVisible();
    expect(managementUrls.every(url => url.startsWith('/api/admin/internal-api/'))).toBeTruthy();
    await page.getByRole('button', { name: 'API clients' }).click();
    await page.getByLabel('Client / company name').fill('Browser test company');
    await page.getByRole('checkbox', { name: 'call-logs/', exact: true }).check();
    await page.getByLabel(/Local test branch/).check();
    await page.getByRole('button', { name: 'Create client and issue credentials' }).click();
    await expect(page.getByText('secret-browser-test')).toBeVisible();
    expect(createPayload.branch_ids).toEqual([branchId]);
    expect(createPayload.permissions).toContain('call-logs');

    await page.getByRole('button', { name: 'API tester' }).click();
    await page.getByLabel('Existing API client').selectOption(clientId);
    await expect(page.getByLabel('Client ID')).toHaveValue(clientId);
    await page.getByLabel('Search Countries').fill('Test');
    await page.getByRole('checkbox', { name: 'Test', exact: true }).check();
    await page.getByLabel('Search Branches').fill('Local test');
    await page.getByRole('checkbox', { name: /Local test branch/ }).check();
    await page.getByLabel('API secret').fill('secret-browser-test');
    await page.getByLabel(/Encryption key/).fill(responseFixture.encryptionKey);
    await page.getByRole('button', { name: 'Send request' }).click();
    await expect(page.getByText(/HTTP 200/)).toBeVisible();
    await page.getByText('Advanced pagination').click();
    await expect(page.getByLabel('Signed cursor')).toHaveValue('signed-test-cursor');
    await page.getByRole('tab', { name: 'Encrypted' }).click();
    await expect(page.getByText(/request-browser-1/)).toBeVisible();
    await page.getByRole('tab', { name: 'Headers' }).click();
    await expect(page.getByText('•••••••• (redacted)')).toBeVisible();
});

test('API tester blocks requests when backend reports the Company API flag disabled', async ({ page }) => {
    let companyRequests = 0;
    await page.route('**/api/admin/internal-api/**', async route => {
        const url = new URL(route.request().url());
        if (url.pathname.endsWith('/overview/')) return route.fulfill({ json: overview });
        if (url.pathname.endsWith('/clients/')) return route.fulfill({ json: { results: [client] } });
        if (url.pathname.endsWith('/branch-choices/')) return route.fulfill({ json: { results: [], has_more: false } });
        if (url.pathname.endsWith('/synchronization/')) return route.fulfill({ json: { ...sync, api_enabled: false, mongodb: 'up' } });
        return route.fulfill({ json: { results: [], security: [], next_cursor: null } });
    });
    await page.route('**/api/internal/v1/**', async route => {
        companyRequests += 1;
        return route.fulfill({ status: 404, json: { error: 'not_found' } });
    });

    await page.goto('/tests/browser/dashboard.html');
    await page.getByRole('button', { name: 'API tester' }).click();
    await expect(page.getByText('MongoDB being connected does not enable the Company API.')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Send request' })).toBeDisabled();
    expect(companyRequests).toBe(0);
});

for (const viewport of [{ width: 375, height: 812 }, { width: 768, height: 1024 }, { width: 1440, height: 900 }]) {
    test(`dashboard fits viewport ${viewport.width}px`, async ({ page }) => {
        await page.route('**/api/admin/internal-api/**', route => {
            const url = new URL(route.request().url());
            if (url.pathname.endsWith('/overview/')) return route.fulfill({ json: overview });
            if (url.pathname.endsWith('/clients/')) return route.fulfill({ json: { results: [client] } });
            if (url.pathname.endsWith('/branch-choices/')) return route.fulfill({ json: { results: [], has_more: false } });
            if (url.pathname.endsWith('/synchronization/')) return route.fulfill({ json: sync });
            return route.fulfill({ json: { results: [], security: [], next_cursor: null } });
        });
        await page.setViewportSize(viewport);
        await page.goto('/tests/browser/dashboard.html');
        await expect(page.getByText('Total clients')).toBeVisible();
        const dimensions = await page.evaluate(() => ({ viewport: document.documentElement.clientWidth, content: document.documentElement.scrollWidth }));
        expect(dimensions.content).toBeLessThanOrEqual(dimensions.viewport + 1);
        await page.getByRole('button', { name: 'Usage & audit' }).click();
        await expect(page.getByText('Request history')).toBeVisible();
    });
}
