import React, { useEffect, useState } from 'react';
import Button from '../../../shared/components/Button';
import { createWebsiteService, getWebsiteServices } from '../api';

const WebsiteServicesPage = () => {
    const [services, setServices] = useState([]);
    const [name, setName] = useState('');
    const [loading, setLoading] = useState(true);
    const [saving, setSaving] = useState(false);
    const [loadError, setLoadError] = useState('');
    const [saveError, setSaveError] = useState('');
    const [status, setStatus] = useState('');

    useEffect(() => {
        const controller = new AbortController();
        getWebsiteServices({ signal: controller.signal })
            .then(({ data }) => setServices(data))
            .catch(() => {
                if (!controller.signal.aborted) setLoadError('Unable to load services. Refresh to retry.');
            })
            .finally(() => {
                if (!controller.signal.aborted) setLoading(false);
            });
        return () => controller.abort();
    }, []);

    const addService = async (event) => {
        event.preventDefault();
        const serviceName = name.trim();
        if (!serviceName || saving || loading) return;
        setSaving(true);
        setSaveError('');
        setStatus('');
        try {
            const { data } = await createWebsiteService(serviceName);
            setServices((current) => [...current, data].sort((a, b) => a.name.localeCompare(b.name)));
            setName('');
            setStatus(`${data.name} added.`);
        } catch (error) {
            const data = error.response?.data;
            setSaveError(data?.name?.[0] || data?.detail || 'Unable to add service. Please try again.');
        } finally {
            setSaving(false);
        }
    };

    return (
        <div className="max-w-2xl space-y-6">
            <h1 className="text-2xl font-semibold text-text-primary">Services</h1>
            <form onSubmit={addService} className="space-y-3 rounded-xl border border-border bg-card p-5">
                <label htmlFor="service-name" className="block text-sm font-medium text-text-primary">Service name</label>
                <div className="flex flex-wrap gap-3">
                    <input
                        id="service-name"
                        value={name}
                        onChange={(event) => setName(event.target.value)}
                        required
                        maxLength={100}
                        disabled={saving}
                        className="min-w-0 flex-1 rounded-lg border border-border bg-background px-3 py-2 text-sm text-text-primary"
                    />
                    <Button type="submit" loading={saving} disabled={loading || !name.trim()}>Add service</Button>
                </div>
                {saveError && <p role="alert" className="text-sm text-danger">{saveError}</p>}
                {status && <p role="status" className="text-sm text-text-secondary">{status}</p>}
            </form>
            <section className="rounded-xl border border-border bg-card p-5">
                <h2 className="font-semibold text-text-primary">Available services</h2>
                {loading && <p role="status" className="mt-2 text-sm text-text-secondary">Loading services…</p>}
                {loadError && <p role="alert" className="mt-2 text-sm text-danger">{loadError}</p>}
                {!loading && !loadError && services.length === 0 && (
                    <p className="mt-2 text-sm text-text-secondary">No services added yet.</p>
                )}
                {services.length > 0 && (
                    <ul className="mt-2 divide-y divide-border text-sm text-text-primary">
                        {services.map((service) => <li key={service.id} className="py-2">{service.name}</li>)}
                    </ul>
                )}
            </section>
        </div>
    );
};

export default WebsiteServicesPage;
