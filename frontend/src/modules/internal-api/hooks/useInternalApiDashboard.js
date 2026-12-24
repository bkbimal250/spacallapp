import { useCallback, useEffect, useState } from 'react';
import { errorMessage, internalApiService } from '../services/internalApiService';

export function useInternalApiDashboard() {
    const [data, setData] = useState({ overview: null, clients: [], branches: [], branchesTruncated: false, sync: null, recentAudit: [] });
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState('');
    const refresh = useCallback(async (signal) => {
        const config = signal ? { signal } : undefined;
        const results = await Promise.allSettled([
            internalApiService.overview(config), internalApiService.clients(config),
            internalApiService.branches(config), internalApiService.synchronization(config), internalApiService.audit({}, config),
        ]);
        if (signal?.aborted) return;
        const [overview, clients, branches, sync, audit] = results;
        setData({
            overview: overview.status === 'fulfilled' ? overview.value.data : null,
            clients: clients.status === 'fulfilled' ? clients.value.data.results || [] : [],
            branches: branches.status === 'fulfilled' ? branches.value.data.results || [] : [],
            branchesTruncated: branches.status === 'fulfilled' && Boolean(branches.value.data.has_more),
            sync: sync.status === 'fulfilled' ? sync.value.data : null,
            recentAudit: audit.status === 'fulfilled' ? audit.value.data.results || [] : [],
        });
        const failed = results.filter(result => result.status === 'rejected');
        setError(failed.length ? errorMessage(failed[0].reason, 'Some management data is unavailable.') : '');
        setLoading(false);
    }, []);
    useEffect(() => {
        const controller = new AbortController();
        Promise.resolve().then(() => refresh(controller.signal));
        return () => controller.abort();
    }, [refresh]);
    const reload = useCallback(() => { setLoading(true); return refresh(); }, [refresh]);
    return { ...data, loading, error, refresh: reload };
}
