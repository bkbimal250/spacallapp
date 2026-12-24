import axiosInstance from '../../../shared/services/axiosInstance';
import { CONFIG } from '../../../app/config';
import { MANAGEMENT_BASE } from '../constants';

const apiOrigin = () => new URL(CONFIG.API_BASE_URL || '/', window.location.origin).origin;
const url = (path) => new URL(`${MANAGEMENT_BASE}${path}`, apiOrigin()).toString();
export const internalApiService = {
    overview: (config) => axiosInstance.get(url('overview/'), config),
    clients: (config) => axiosInstance.get(url('clients/'), config),
    branches: (config) => axiosInstance.get(url('branch-choices/'), config),
    synchronization: (config) => axiosInstance.get(url('synchronization/'), config),
    audit: (params, config) => axiosInstance.get(url('audit/'), { ...config, params }),
    createClient: (body) => axiosInstance.post(url('clients/'), body),
    updateClient: (id, body) => axiosInstance.patch(url(`clients/${id}/`), body),
    rotate: (id, kind) => axiosInstance.post(url(`clients/${id}/rotate/${kind}/`)),
    revoke: (id, reason) => axiosInstance.post(url(`clients/${id}/revoke/`), { reason }),
    syncAction: (action) => axiosInstance.post(url('synchronization/'), { action }),
};

export const errorMessage = (error, fallback) => {
    const status = error?.response?.status;
    const detail = error?.response?.data?.detail || error?.response?.data?.error;
    if (detail) return detail;
    if (status === 401) return 'Your session is not authenticated. Sign in again, then retry this management request.';
    if (status === 403) return 'This action requires a Super Admin account. Check your current role and permissions.';
    if (status === 404) return 'Management route not found. Confirm the backend is running the current URL configuration and that the request uses /api/admin/internal-api/ at the API origin.';
    if (error?.code === 'ECONNREFUSED' || error?.code === 'ERR_NETWORK') return 'The Django API server could not be reached. Confirm it is running at the configured API origin.';
    if (error?.code === 'ECONNABORTED') return 'The request timed out. Check backend and database availability, then refresh.';
    return fallback;
};
