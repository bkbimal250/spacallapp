import { afterEach, describe, expect, it, vi } from 'vitest';
import axiosInstance from '../../../shared/services/axiosInstance';
import { internalApiService } from './internalApiService';

describe('internal API management URL construction', () => {
    afterEach(() => vi.restoreAllMocks());

    it('uses the root management route even when Axios baseURL includes /api/v1', async () => {
        const get = vi.spyOn(axiosInstance, 'get').mockResolvedValue({ data: { results: [] } });
        await internalApiService.clients();
        expect(get.mock.calls[0][0]).toBe('http://127.0.0.1:8000/api/admin/internal-api/clients/');
        expect(get.mock.calls[0][0]).not.toContain('/api/v1/api/');
    });

    it('uses the real revoke endpoint and passes only the optional reason in the body', async () => {
        const post = vi.spyOn(axiosInstance, 'post').mockResolvedValue({ data: {} });
        await internalApiService.revoke('mc_test', 'Requested by owner');
        expect(post).toHaveBeenCalledWith('http://127.0.0.1:8000/api/admin/internal-api/clients/mc_test/revoke/', { reason: 'Requested by owner' });
    });
});
