import React, { useEffect, useState } from 'react';
import axios from '../../shared/services/axiosInstance';
import Button from '../../shared/components/Button';
import Modal from '../../shared/components/Modal';
import Pagination from '../../shared/components/Pagination';
import Table from '../../shared/components/Table';
import SearchableSelect from '../../shared/components/SearchableSelect';
import BranchSearchSelect from '../webleads/components/BranchSearchSelect';
import { locationsAPI } from '../locations/api';

const base = '/cmfeedback';
const pageSize = 50;
const fields = [
    ['total_calls', 'Total calls'],
    ['cheap_other_calls', 'Cheap / other calls'],
    ['genuine_enquiries', 'Genuine enquiries'],
    ['whatsapp_enquiries', 'WhatsApp enquiries'],
    ['justdial_enquiries', 'Justdial enquiries'],
    ['appointments_calls', 'Appointment calls'],
    ['clients_visited', 'Clients visited'],
];
const fieldLabels = Object.fromEntries([...fields, ['remarks', 'Remarks']]);
const control = 'mt-1 block w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-text-primary';
const defaultFilters = { period: 'today' };
const periods = [
    ['today', 'Today'], ['yesterday', 'Yesterday'], ['custom', 'Custom'], ['all', 'All'],
];
const timestamp = new Intl.DateTimeFormat('en-IN', {
    timeZone: 'Asia/Kolkata', dateStyle: 'medium', timeStyle: 'short',
});
const displayTime = (value) => timestamp.format(new Date(value));
const errorMessage = (error, fallback) => {
    const data = error.response?.data;
    return data?.detail || data?.non_field_errors?.[0] || fallback;
};

function SelectFilter({ label, value, onChange, options, empty, disabled }) {
    return (
        <div className="min-w-0">
            <span className="mb-1 block text-xs font-medium text-text-secondary">{label}</span>
            <SearchableSelect
                options={options.map(({ id, name }) => ({ value: String(id), label: name }))}
                value={value || ''}
                onChange={onChange}
                placeholder={empty}
                disabled={disabled}
            />
        </div>
    );
}

function FeedbackDetails({ id, onClose }) {
    const [feedback, setFeedback] = useState(null);
    const [error, setError] = useState('');

    useEffect(() => {
        const controller = new AbortController();
        axios.get(base + '/records/' + id + '/', { signal: controller.signal })
            .then(({ data }) => setFeedback(data))
            .catch(() => {
                if (!controller.signal.aborted) setError('Unable to load feedback details.');
            });
        return () => controller.abort();
    }, [id]);

    return (
        <Modal isOpen onClose={onClose} title="Daily Feedback Details">
            {error ? <p role="alert">{error}</p> : !feedback ? <p role="status">Loading feedback…</p> : (
                <div className="space-y-5">
                    <dl className="grid gap-3 sm:grid-cols-2">
                        {[
                            ['Branch', feedback.branch_name],
                            ['Location', Object.values(feedback.location).filter(Boolean).join(', ')],
                            ['Manager', feedback.manager_name],
                            ['Device', feedback.device_name],
                            ['Feedback date', feedback.feedback_date],
                            ['Submission', '#' + feedback.submission_sequence + ' · ' + feedback.daily_submission_count + '/' + feedback.maximum_submissions],
                            ['Daily requirement', feedback.daily_requirement_completed ? 'Completed' : 'Pending'],
                            ['Submitted (IST)', displayTime(feedback.submitted_at)],
                            ['Last modified (IST)', displayTime(feedback.updated_at)],
                            ['Source', feedback.source === 'android' ? 'Android' : feedback.source],
                            ...fields.map(([field, label]) => [label, feedback[field]]),
                            ['Remarks', feedback.remarks],
                        ].map(([label, value]) => (
                            <div key={label}>
                                <dt className="text-sm text-text-secondary">{label}</dt>
                                <dd className="whitespace-pre-wrap break-words">{value === '' || value == null ? '—' : value}</dd>
                            </div>
                        ))}
                    </dl>
                    <section>
                        <h3 className="mb-2 font-semibold">Modification history</h3>
                        {!feedback.edits.length && <p className="text-sm text-text-secondary">No edits.</p>}
                        {feedback.edits.map((edit) => (
                            <div key={edit.id} className="mb-2 rounded-lg border border-border p-3 text-sm">
                                <p className="font-medium">{edit.editor_name} · {displayTime(edit.edited_at)} IST</p>
                                <ul className="mt-2 space-y-1">
                                    {Object.entries(edit.changes).map(([field, change]) => (
                                        <li className="whitespace-pre-wrap break-words" key={field}>
                                            {fieldLabels[field]}: {change.before === '' ? '—' : change.before} → {change.after === '' ? '—' : change.after}
                                        </li>
                                    ))}
                                </ul>
                            </div>
                        ))}
                    </section>
                </div>
            )}
        </Modal>
    );
}

export default function CMFeedbackPage() {
    const [view, setView] = useState('records');
    const [draft, setDraft] = useState(defaultFilters);
    const [filters, setFilters] = useState(defaultFilters);
    const [page, setPage] = useState(1);
    const [data, setData] = useState(null);
    const [error, setError] = useState('');
    const [optionsError, setOptionsError] = useState('');
    const [states, setStates] = useState([]);
    const [cities, setCities] = useState([]);
    const [areas, setAreas] = useState([]);
    const [managers, setManagers] = useState([]);
    const [detailId, setDetailId] = useState(null);

    useEffect(() => {
        let active = true;
        Promise.all([locationsAPI.getStateOptions(), axios.get(base + '/managers/')])
            .then(([statesResponse, managersResponse]) => {
                if (!active) return;
                setStates(statesResponse.data);
                setManagers(managersResponse.data);
            })
            .catch(() => { if (active) setOptionsError('Unable to load location or manager options.'); });
        return () => { active = false; };
    }, []);

    useEffect(() => {
        let active = true;
        if (draft.state) locationsAPI.getCityOptions({ state_id: draft.state })
            .then(({ data }) => { if (active) setCities(data); })
            .catch(() => { if (active) setOptionsError('Unable to load city options.'); });
        return () => { active = false; };
    }, [draft.state]);

    useEffect(() => {
        let active = true;
        if (draft.city) locationsAPI.getAreaOptions({ city_id: draft.city })
            .then(({ data }) => { if (active) setAreas(data); })
            .catch(() => { if (active) setOptionsError('Unable to load area options.'); });
        return () => { active = false; };
    }, [draft.city]);

    useEffect(() => {
        const controller = new AbortController();
        const params = Object.fromEntries(Object.entries(filters).filter(([key, value]) => value && (view === 'branches' || key !== 'status')));
        axios.get(base + '/' + view + '/', { params: { ...params, page, page_size: pageSize }, signal: controller.signal })
            .then(({ data }) => { setData(data); setError(''); })
            .catch((error) => {
                if (!controller.signal.aborted) setError(errorMessage(error, 'Unable to load feedback. Apply filters to retry.'));
            });
        return () => controller.abort();
    }, [filters, page, view]);

    const update = (key, value, reset = []) => {
        if (key === 'country' || key === 'state') setCities([]);
        if (key === 'country' || key === 'state' || key === 'city') setAreas([]);
        setDraft((current) => ({
            ...current, ...Object.fromEntries(reset.map((field) => [field, ''])), [key]: value,
        }));
    };
    const changeView = (next) => {
        if (next === view) return;
        setData(null);
        setError('');
        setView(next);
        setPage(1);
    };
    const countries = [...new Set(states.map((state) => state.country).filter(Boolean))].sort()
        .map((country) => ({ id: country, name: country }));
    const recordColumns = [
        { header: 'Feedback date', accessor: 'feedback_date' },
        { header: 'Submitted (IST)', render: (row) => displayTime(row.submitted_at) },
        { header: 'Branch', accessor: 'branch_name' },
        { header: 'Manager', accessor: 'manager_name' },
        { header: 'Submission', render: (row) => '#' + row.submission_sequence + ' · ' + row.daily_submission_count + '/' + row.maximum_submissions },
        { header: 'Daily requirement', render: (row) => row.daily_requirement_completed ? 'Completed' : 'Pending' },
        { header: 'Source', render: (row) => row.source === 'android' ? 'Android' : row.source },
        ...fields.map(([field, label]) => ({ header: label, accessor: field })),
        { header: 'Remarks', accessor: 'remarks' },
        { header: 'Details', render: (row) => <Button size="sm" variant="outline" onClick={() => setDetailId(row.id)}>View</Button> },
    ];
    const branchColumns = [
        { header: 'Branch', accessor: 'spa_name' },
        { header: 'Submitted days', accessor: 'submitted_days' },
        { header: 'Pending days', accessor: 'pending_days' },
        { header: 'Submissions', accessor: 'submission_count' },
    ];
    const summary = view === 'records'
        ? [['Submitted records', data?.count], ...fields.map(([field, label]) => [label, data?.totals?.[field]])]
        : [['Branches', data?.count], ['Submitted branch days', data?.totals.submitted_days], ['Pending branch days', data?.totals.pending_days]];

    return (
        <div className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-3">
                <h1 className="text-xl font-semibold text-text-primary">CM Feedback</h1>
                <div className="flex flex-wrap gap-1" aria-label="Feedback views">
                    <Button size="sm" variant={view === 'records' ? 'primary' : 'outline'} onClick={() => changeView('records')}>Submitted feedback</Button>
                    <Button size="sm" variant={view === 'branches' ? 'primary' : 'outline'} onClick={() => changeView('branches')}>Branch report</Button>
                </div>
            </div>
            <form className="space-y-3 rounded-xl border border-border bg-card p-3" onSubmit={(event) => {
                event.preventDefault();
                setPage(1);
                const next = { ...draft };
                if (next.period !== 'custom') {
                    delete next.start_date;
                    delete next.end_date;
                }
                setFilters(next);
            }}>
                <div className="flex flex-wrap items-center gap-2">
                    <span className="text-xs font-medium text-text-secondary">Period</span>
                    <div className="flex flex-wrap gap-1" aria-label="Date period">
                        {periods.map(([value, label]) => (
                            <Button key={value} type="button" size="sm" variant={draft.period === value ? 'primary' : 'outline'}
                                onClick={() => {
                                    update('period', value);
                                    if (value !== 'custom') {
                                        setFilters((current) => {
                                            const rest = { ...current };
                                            delete rest.start_date;
                                            delete rest.end_date;
                                            return { ...rest, period: value };
                                        });
                                        setPage(1);
                                    }
                                }}>
                                {label}
                            </Button>
                        ))}
                    </div>
                    {draft.period === 'custom' && (
                        <>
                            <label className="text-xs text-text-secondary">From
                                <input type="date" required className={control} value={draft.start_date || ''} onChange={(event) => update('start_date', event.target.value)} />
                            </label>
                            <label className="text-xs text-text-secondary">To
                                <input type="date" required className={control} value={draft.end_date || ''} onChange={(event) => update('end_date', event.target.value)} />
                            </label>
                        </>
                    )}
                </div>
                <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
                    <SelectFilter label="Country" empty="All countries" value={draft.country} options={countries} onChange={(value) => update('country', value, ['state', 'city', 'area', 'branch'])} />
                    <SelectFilter label="State" empty="All states" value={draft.state} options={states.filter((state) => !draft.country || state.country === draft.country)} onChange={(value) => update('state', value, ['city', 'area', 'branch'])} />
                    <SelectFilter label="City" empty="All cities" value={draft.city} options={cities} disabled={!draft.state} onChange={(value) => update('city', value, ['area', 'branch'])} />
                    <SelectFilter label="Area" empty="All areas" value={draft.area} options={areas} disabled={!draft.city} onChange={(value) => update('area', value, ['branch'])} />
                    <div>
                        <span className="text-xs font-medium text-text-secondary">Branch</span>
                        <BranchSearchSelect className="mt-1" value={draft.branch} onChange={(value) => update('branch', value)} />
                    </div>
                    <SelectFilter label={view === 'records' ? 'Submitting manager' : 'Assigned manager'} empty="All managers" value={draft.manager} options={managers.map((manager) => ({ id: manager.id, name: manager.full_name }))} onChange={(value) => update('manager', value)} />
                    {view === 'branches' && (
                        <SelectFilter label="Submission status" empty="All branches" value={draft.status} options={[
                            { id: 'submitted', name: 'Has submitted days' }, { id: 'pending', name: 'Has pending days' },
                        ]} onChange={(value) => update('status', value)} />
                    )}
                </div>
                {optionsError && <p role="alert" className="text-sm text-danger">{optionsError}</p>}
                <div className="flex gap-2">
                    <Button type="submit" size="sm">Apply filters</Button>
                    <Button type="button" size="sm" variant="outline" onClick={() => {
                        setDraft(defaultFilters); setFilters(defaultFilters); setPage(1); setCities([]); setAreas([]);
                    }}>Reset</Button>
                </div>
            </form>

            {error ? <p role="alert" className="text-danger">{error}</p> : !data ? <p role="status">Loading feedback…</p> : (
                <>
                    <p className="text-sm text-text-secondary">
                        {filters.period === 'all' ? 'All time' : data.start_date === data.end_date ? data.start_date : data.start_date + ' to ' + data.end_date}
                        {view === 'branches' && ' · Currently active branches'}
                    </p>
                    {view === 'records' && <p className="text-xs text-text-secondary">Totals use the latest submission per branch and day to avoid double counting.</p>}
                    {view === 'branches' && data.submission_distribution && (
                        <section>
                            <h2 className="text-sm font-semibold">Submissions per branch and day</h2>
                            <dl className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-5">
                                {[0, 1, 2, 3, 4].map((n) => (
                                    <div key={n} className="rounded-lg border border-border bg-card px-3 py-2">
                                        <dt className="text-xs text-text-secondary">{n} submissions</dt>
                                        <dd className="font-semibold">{(data.submission_distribution[n] ?? 0).toLocaleString()}</dd>
                                        <dd className="text-xs text-text-secondary">{n < (data.minimum_required_submissions ?? 1) ? 'Mandatory pending' : 'Requirement completed'}</dd>
                                    </div>
                                ))}
                            </dl>
                        </section>
                    )}
                    <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4 xl:grid-cols-8">
                        {summary.map(([label, value]) => (
                            <div key={label} className="rounded-lg border border-border bg-card px-3 py-2">
                                <dt className="text-xs text-text-secondary">{label}</dt>
                                <dd className="text-lg font-semibold text-text-primary">{value?.toLocaleString() ?? '—'}</dd>
                            </div>
                        ))}
                    </dl>
                    <Table
                        columns={view === 'records' ? recordColumns : branchColumns}
                        data={data.results}
                        rowClassName={view === 'records' ? (row) => row.total_calls < 25 ? 'bg-red-500/20' : '' : undefined}
                    />
                    <Pagination currentPage={page} totalPages={Math.ceil(data.count / pageSize)} onPageChange={setPage} totalCount={data.count} pageSize={pageSize} />
                </>
            )}
            {detailId && <FeedbackDetails key={detailId} id={detailId} onClose={() => setDetailId(null)} />}
        </div>
    );
}
