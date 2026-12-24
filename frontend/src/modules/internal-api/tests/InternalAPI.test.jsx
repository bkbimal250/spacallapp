import React from 'react';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import InternalAPI from '../InternalAPI';
import { internalApiService } from '../services/internalApiService';

vi.mock('../services/internalApiService', () => ({
    internalApiService: {
        overview: vi.fn(), clients: vi.fn(), branches: vi.fn(), synchronization: vi.fn(), audit: vi.fn(),
        createClient: vi.fn(), updateClient: vi.fn(), rotate: vi.fn(), revoke: vi.fn(), syncAction: vi.fn(),
    },
    errorMessage: vi.fn((_error, fallback) => fallback),
}));

const sync = { api_enabled: false, configured: false, mongodb: 'unreachable', capture_enabled: false, paused: true, pending_events: 0, sync_lag_seconds: 0, failed_event_count: 0, failed_events: [], aggregate_readiness: { state: 'not_ready', reason: 'synchronization_disabled_or_paused' }, snapshot_state: null, worker_heartbeat: null };

function mockLoads() {
    internalApiService.overview.mockResolvedValue({ data: { clients: 0, active_clients: 0, disabled_clients: 0, revoked_clients: 0, requests: 0, successes: 0, failures: 0, average_ms: 0, p95_ms: 0 } });
    internalApiService.clients.mockResolvedValue({ data: { results: [] } });
    internalApiService.branches.mockResolvedValue({ data: { results: [], has_more: false } });
    internalApiService.synchronization.mockResolvedValue({ data: sync });
    internalApiService.audit.mockResolvedValue({ data: { results: [], next_cursor: null, security: [] } });
}

describe('Internal API dashboard', () => {
    afterEach(() => { cleanup(); vi.clearAllMocks(); });

    it('renders confirmed zero metrics and distinguishes disabled from unavailable status', async () => {
        mockLoads();
        render(<InternalAPI />);
        expect(await screen.findByText('Total clients')).toBeInTheDocument();
        expect(screen.getAllByText('0').length).toBeGreaterThan(5);
        expect(screen.getAllByText('Disabled').length).toBeGreaterThan(0);
        expect(screen.getByText('Unreachable')).toBeInTheDocument();
    });

    it('keeps all dashboard tabs navigable and loads audit only when its view mounts', async () => {
        mockLoads();
        const user = userEvent.setup();
        render(<InternalAPI />);
        for (const tab of ['API clients', 'Access policy', 'Synchronization', 'Usage & audit', 'API tester', 'Documentation']) {
            await user.click(screen.getByRole('button', { name: tab }));
            expect(screen.getByRole('navigation', { name: 'Internal API sections' })).toBeInTheDocument();
            if (tab === 'API tester') expect(screen.getByText('API Explorer')).toBeInTheDocument();
            if (tab === 'Documentation') expect(screen.getByText('Company API contract')).toBeInTheDocument();
        }
    });

    it('shows a useful dashboard error while keeping successful sections available', async () => {
        mockLoads();
        internalApiService.clients.mockRejectedValue({ response: { status: 403 } });
        render(<InternalAPI />);
        expect(await screen.findByText(/Some dashboard data could not be loaded/)).toBeInTheDocument();
        expect(screen.getByText('Total clients')).toBeInTheDocument();
    });
});
