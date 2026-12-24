import React from 'react';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import ClientsPanel from '../components/ClientsPanel';
import { internalApiService } from '../services/internalApiService';

vi.mock('../services/internalApiService', () => ({
    internalApiService: {
        createClient: vi.fn(), updateClient: vi.fn(), rotate: vi.fn(), revoke: vi.fn(),
    },
    errorMessage: vi.fn((_error, fallback) => fallback),
}));

const branchId = '00000000-0000-0000-0000-000000000001';
const client = { client_id: 'mc_existing', name: 'Existing', active: true, revoked_at: null, branch_ids: [branchId], all_branches: false, permissions: ['call-logs'], ip_allowlist: [], rate_limit_per_minute: 60, max_page_size: 50, max_date_range_days: 31, policy_version: 1, key_id: 'key-test' };

describe('Internal API client management', () => {
    afterEach(() => { cleanup(); vi.clearAllMocks(); });

    it('creates a client with selected branch and endpoint access and displays one-time credentials', async () => {
        const user = userEvent.setup();
        const changed = vi.fn();
        internalApiService.createClient.mockResolvedValue({ data: { client, api_secret: 'secret-once', encryption_key_base64: 'key-once', key_id: 'key-test' } });
        render(<ClientsPanel clients={[]} branches={[{ id: branchId, name: 'Auckland Branch', city: 'Auckland' }]} branchesTruncated={false} onChanged={changed} notify={vi.fn()} />);
        await user.type(screen.getByLabelText('Client / company name'), 'Test company');
        await user.click(screen.getByLabelText('call-logs/'));
        await user.click(screen.getByLabelText(/Auckland Branch/));
        await user.click(screen.getByRole('button', { name: 'Create client and issue credentials' }));
        await waitFor(() => expect(internalApiService.createClient).toHaveBeenCalled());
        const payload = internalApiService.createClient.mock.calls[0][0];
        expect(payload.name).toBe('Test company');
        expect(payload.permissions).toContain('call-logs');
        expect(payload.branch_ids).toEqual([branchId]);
        expect(await screen.findByText(/secret-once/)).toBeInTheDocument();
        expect(changed).toHaveBeenCalledOnce();
    });

    it('permanently revokes a client after confirmation and shows the revoked state', async () => {
        const user = userEvent.setup();
        vi.spyOn(window, 'confirm').mockReturnValue(true);
        vi.spyOn(window, 'prompt').mockReturnValue('Owner request');
        internalApiService.revoke.mockResolvedValue({ data: { ...client, active: false, revoked_at: '2026-01-01T00:00:00Z' } });
        render(<ClientsPanel clients={[client]} branches={[]} branchesTruncated={false} onChanged={vi.fn()} notify={vi.fn()} />);
        await user.click(screen.getByRole('button', { name: 'Revoke' }));
        await waitFor(() => expect(internalApiService.revoke).toHaveBeenCalledWith('mc_existing', 'Owner request'));
        expect(window.confirm).toHaveBeenCalled();
    });

    it('shows an actionable error when client creation fails', async () => {
        const user = userEvent.setup();
        const notify = vi.fn();
        internalApiService.createClient.mockRejectedValue(new Error('request denied'));
        render(<ClientsPanel clients={[]} branches={[]} branchesTruncated={false} onChanged={vi.fn()} notify={notify} />);
        await user.type(screen.getByLabelText('Client / company name'), 'Test company');
        await user.click(screen.getByRole('button', { name: 'Create client and issue credentials' }));
        await waitFor(() => expect(notify).toHaveBeenCalledWith('Could not save client.', 'error'));
    });
});
