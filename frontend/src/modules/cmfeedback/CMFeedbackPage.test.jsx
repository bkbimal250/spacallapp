// @vitest-environment jsdom
import React from 'react';
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import CMFeedbackPage from './CMFeedbackPage';
import axios from '../../shared/services/axiosInstance';

vi.mock('../../shared/services/axiosInstance', () => ({ default: { get: vi.fn() } }));
vi.mock('../locations/api', () => ({ locationsAPI: {
    getStateOptions: () => Promise.resolve({ data: [{ id: 'state', name: 'State', country: 'India' }] }),
    getCityOptions: () => Promise.resolve({ data: [{ id: 'city', name: 'City' }] }),
    getAreaOptions: () => Promise.resolve({ data: [{ id: 'area', name: 'Area' }] }),
} }));
vi.mock('../webleads/components/BranchSearchSelect', () => ({ default: ({ value, onChange }) => (
    <select aria-label="Branch filter" value={value || ''} onChange={(e) => onChange(e.target.value)}>
        <option value="" /><option value="branch">Branch</option>
    </select>
) }));
vi.mock('../../shared/components/SearchableSelect', () => ({ default: ({ value, onChange, options, placeholder, disabled }) => (
    <select aria-label={placeholder} value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)}>
        <option value="" />{options.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
    </select>
) }));
vi.mock('../../shared/components/Table', () => ({ default: ({ columns, data, rowClassName }) => (
    <div>{columns.map((column) => <span key={column.header}>{column.header}</span>)}
        {data.map((row) => <div key={row.id} className={rowClassName?.(row)}>{columns.map((column) => (
            <span key={column.header}>{column.render ? column.render(row) : row[column.accessor]}</span>
        ))}</div>)}</div>
) }));

afterEach(() => { cleanup(); vi.clearAllMocks(); });

it('shows individual submissions and branch-day distribution with existing period filters', async () => {
    const row = { id: '1', branch_name: 'Branch A', manager_name: 'Manager A', feedback_date: '2026-06-10',
        submitted_at: '2026-06-10T08:00:00Z', submission_sequence: 2, daily_submission_count: 2,
        maximum_submissions: 4, daily_requirement_completed: true, total_calls: 20 };
    axios.get.mockImplementation((url) => {
        if (url.endsWith('/managers/')) return Promise.resolve({ data: [] });
        if (url.endsWith('/branches/')) return Promise.resolve({ data: { count: 1, results: [
            { id: 'b', spa_name: 'Branch A', submitted_days: 1, pending_days: 0, submission_count: 2 }
        ], totals: { submitted_days: 1, pending_days: 0 }, submission_distribution: { 0: 0, 2: 1 },
        minimum_required_submissions: 1 } });
        return Promise.resolve({ data: { count: 1, results: [row], totals: { total_calls: 20 } } });
    });
    render(<CMFeedbackPage />);
    expect(await screen.findByText('#2 · 2/4')).toBeTruthy();
    expect(screen.getByText('Completed')).toBeTruthy();
    expect(screen.getByText('#2 · 2/4').parentElement.className).toContain('bg-red-500/20');
    fireEvent.click(screen.getByText('Branch report'));
    expect(await screen.findByText('Submissions per branch and day')).toBeTruthy();
    expect(screen.getByText('0 submissions')).toBeTruthy();
    fireEvent.click(screen.getByText('Yesterday'));
    await waitFor(() => expect(axios.get).toHaveBeenCalledWith('/cmfeedback/branches/',
        expect.objectContaining({ params: expect.objectContaining({ period: 'yesterday' }) })));
});

it('applies location, branch and manager filters together', async () => {
    axios.get.mockImplementation((url) => Promise.resolve({ data: url.endsWith('/managers/')
        ? [{ id: 'manager', full_name: 'Manager' }]
        : { count: 0, results: [], totals: {} } }));
    render(<CMFeedbackPage />);
    await waitFor(() => expect(screen.getByLabelText('All states').options.length).toBeGreaterThan(1));
    fireEvent.change(screen.getByLabelText('All countries'), { target: { value: 'India' } });
    fireEvent.change(screen.getByLabelText('All states'), { target: { value: 'state' } });
    await waitFor(() => expect(screen.getByLabelText('All cities').options.length).toBeGreaterThan(1));
    fireEvent.change(screen.getByLabelText('All cities'), { target: { value: 'city' } });
    await waitFor(() => expect(screen.getByLabelText('All areas').options.length).toBeGreaterThan(1));
    fireEvent.change(screen.getByLabelText('All areas'), { target: { value: 'area' } });
    fireEvent.change(screen.getByLabelText('Branch filter'), { target: { value: 'branch' } });
    fireEvent.change(screen.getByLabelText('All managers'), { target: { value: 'manager' } });
    fireEvent.click(screen.getByText('Apply filters'));
    await waitFor(() => expect(axios.get).toHaveBeenCalledWith('/cmfeedback/records/',
        expect.objectContaining({ params: expect.objectContaining({
            country: 'India', state: 'state', city: 'city', area: 'area', branch: 'branch', manager: 'manager'
        }) })));
});
