import React, { useCallback, useEffect, useRef, useState } from 'react';
import OverviewPanel from './components/OverviewPanel';
import ClientsPanel from './components/ClientsPanel';
import AccessPanel from './components/AccessPanel';
import SyncPanel from './components/SyncPanel';
import AuditPanel from './components/AuditPanel';
import DocumentationPanel from './components/DocumentationPanel';
import ApiTesterPanel from './components/ApiTesterPanel';
import { Button } from './components/ui';
import { useInternalApiDashboard } from './hooks/useInternalApiDashboard';

const tabs = [
    ['overview', 'Overview'], ['clients', 'API clients'], ['access', 'Access policy'],
    ['sync', 'Synchronization'], ['audit', 'Usage & audit'], ['tester', 'API tester'], ['docs', 'Documentation'],
];

export default function InternalAPI() {
    const [activeTab, setActiveTab] = useState('overview');
    const [toast, setToast] = useState(null);
    const toastTimer = useRef(null);
    const dashboard = useInternalApiDashboard();
    const notify = useCallback((message, tone = 'success') => {
        window.clearTimeout(toastTimer.current);
        setToast({ message, tone });
        toastTimer.current = window.setTimeout(() => setToast(null), 4500);
    }, []);
    useEffect(() => () => window.clearTimeout(toastTimer.current), []);
    const panel = {
        overview: <OverviewPanel overview={dashboard.overview} sync={dashboard.sync} recentAudit={dashboard.recentAudit} loading={dashboard.loading} />,
        clients: <ClientsPanel clients={dashboard.clients} branches={dashboard.branches} branchesTruncated={dashboard.branchesTruncated} onChanged={dashboard.refresh} notify={notify} />,
        access: <AccessPanel clients={dashboard.clients} branches={dashboard.branches} />,
        sync: <SyncPanel sync={dashboard.sync} onChanged={dashboard.refresh} notify={notify} />,
        audit: <AuditPanel clients={dashboard.clients} notify={notify} />,
        tester: <ApiTesterPanel clients={dashboard.clients} branches={dashboard.branches} branchesTruncated={dashboard.branchesTruncated} apiEnabled={dashboard.sync?.api_enabled} sync={dashboard.sync} onOpenSync={() => setActiveTab("sync")} />,
        docs: <DocumentationPanel />,
    }[activeTab];

    return <main className="mx-auto max-w-[1600px] space-y-5 p-4 md:p-6">
        <header className="flex flex-wrap items-start justify-between gap-4">
            <div><p className="text-xs font-semibold uppercase tracking-[0.16em] text-primary">Platform administration</p><h1 className="mt-1 text-2xl font-semibold text-text-primary sm:text-3xl">Internal API</h1><p className="mt-1 max-w-2xl text-sm text-text-secondary">Manage company credentials, branch access, API usage, and MongoDB sync health.</p></div>
            <Button variant="quiet" disabled={dashboard.loading} onClick={dashboard.refresh}>{dashboard.loading ? 'Refreshing…' : 'Refresh status'}</Button>
        </header>
        {dashboard.error && <div role="status" className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-sm text-amber-900 dark:text-amber-200">Some dashboard data could not be loaded: {dashboard.error}. Other sections may remain available.</div>}
        {!dashboard.loading && !dashboard.overview && !dashboard.error && <div role="status" className="rounded-lg border border-border bg-card p-3 text-sm text-text-secondary">Overview data was not returned. Use Refresh status or check the management API response.</div>}
        <nav aria-label="Internal API sections" className="flex gap-2 overflow-x-auto border-b border-border pb-2">{tabs.map(([id, label]) => <button key={id} type="button" aria-current={activeTab === id ? 'page' : undefined} onClick={() => setActiveTab(id)} className={`shrink-0 rounded-lg px-3 py-2 text-sm font-medium transition ${activeTab === id ? 'bg-primary text-white' : 'text-text-secondary hover:bg-card hover:text-text-primary'}`}>{label}</button>)}</nav>
        <div key={activeTab}>{panel}</div>
        {toast && <div role={toast.tone === 'error' ? 'alert' : 'status'} aria-live="polite" className={`fixed bottom-4 right-4 z-50 max-w-sm rounded-lg px-4 py-3 text-sm text-white shadow-lg ${toast.tone === 'error' ? 'bg-danger' : 'bg-slate-800'}`}>{toast.message}</div>}
    </main>;
}
