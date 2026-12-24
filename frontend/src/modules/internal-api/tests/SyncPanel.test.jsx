import React from 'react';
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import SyncPanel from '../components/SyncPanel';

describe('Internal API synchronization status', () => {
    it('separates a successful MongoDB ping from incomplete aggregate readiness', () => {
        render(<SyncPanel sync={{
            mongodb: 'up', mongodb_reason: 'reachable', api_enabled: false, configured: false,
            control_exists: false, capture_enabled: false, paused: true, pending_events: 0, sync_lag_seconds: 0,
            failed_event_count: 0, failed_events: [], snapshot_state: null, sync_state: null,
            reconcile_state: null, worker_heartbeat: null,
            aggregate_readiness: { state: 'not_ready', reason: 'historical_snapshot_incomplete' },
        }} onChanged={() => Promise.resolve()} notify={() => {}} />);
        expect(screen.getByText('Connected')).toBeInTheDocument();
        expect(screen.getByText(/MongoDB ping succeeded/)).toBeInTheDocument();
        expect(screen.getByText('not_ready')).toBeInTheDocument();
        expect(screen.getByText(/historical snapshot and rollups have not completed/)).toBeInTheDocument();
        expect(screen.getByText('Not initialized')).toBeInTheDocument();
        expect(screen.getByText(/No SyncControl row exists/)).toBeInTheDocument();
    });
});
