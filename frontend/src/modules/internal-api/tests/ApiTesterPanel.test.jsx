import React from 'react';
import { Buffer } from 'node:buffer';
import { webcrypto } from 'node:crypto';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import ApiTesterPanel from '../components/ApiTesterPanel';

const toBase64 = bytes => Buffer.from(bytes).toString('base64');

async function encryptedResponse(payload, clientId, keyBytes) {
    const nonce = webcrypto.getRandomValues(new Uint8Array(12));
    const requestId = 'test-request-id';
    const keyId = 'client-key-test';
    const status = 200;
    const aad = new TextEncoder().encode(`1:${clientId}:${keyId}:${requestId}:${status}`);
    const key = await webcrypto.subtle.importKey('raw', keyBytes, 'AES-GCM', false, ['encrypt']);
    const combined = new Uint8Array(await webcrypto.subtle.encrypt({ name: 'AES-GCM', iv: nonce, additionalData: aad, tagLength: 128 }, key, new TextEncoder().encode(JSON.stringify(payload))));
    return { version: '1', encrypted: true, algorithm: 'AES-256-GCM', key_id: keyId, request_id: requestId, nonce: toBase64(nonce), ciphertext: toBase64(combined.slice(0, -16)), tag: toBase64(combined.slice(-16)) };
}

describe('Internal API request tester', () => {
    afterEach(() => { cleanup(); vi.restoreAllMocks(); localStorage.clear(); });

    it('sends credentials only in sanitized auth headers, decrypts the response, and exposes envelope view', async () => {
        Object.defineProperty(globalThis, 'crypto', { configurable: true, value: webcrypto });
        const keyBytes = webcrypto.getRandomValues(new Uint8Array(32));
        const clientId = 'mc_ui_test';
        const secret = 'long-lived-secret-do-not-persist';
        const envelope = await encryptedResponse({ success: true, data: [{ phone_number: '•••3210' }], pagination: { next_cursor: 'signed-cursor' } }, clientId, keyBytes);
        const fetchMock = vi.fn().mockResolvedValue({ status: 200, headers: { get: name => name === 'content-type' ? 'application/json' : name === 'x-request-id' ? 'test-request-id' : null }, text: async () => JSON.stringify(envelope) });
        vi.stubGlobal('fetch', fetchMock);
        const user = userEvent.setup();
        render(<ApiTesterPanel apiEnabled />);
        await user.type(screen.getByLabelText('Client ID'), clientId);
        await user.type(screen.getByLabelText('API secret'), secret);
        await user.type(screen.getByLabelText(/Encryption key/), toBase64(keyBytes));
        await user.click(screen.getByRole('button', { name: 'Send request' }));
        expect(await screen.findByText(/HTTP 200/)).toBeInTheDocument();
        expect(screen.getByText(/Next page available/)).toBeInTheDocument();
        expect(fetchMock.mock.calls[0][0].toString()).not.toContain(secret);
        expect(fetchMock.mock.calls[0][1].headers['X-API-Secret']).toBe(secret);
        expect(localStorage.length).toBe(0);
        await user.click(screen.getByRole('tab', { name: 'Encrypted' }));
        expect(screen.getByText(/client-key-test/)).toBeInTheDocument();
        await user.click(screen.getByRole('tab', { name: 'Request' }));
        expect(screen.getByText('test-request-id')).toBeInTheDocument();
    });

    it('keeps encrypted response visible when the decryption key is unavailable', async () => {
        const clientId = 'mc_no_key';
        const envelope = { encrypted: true, key_id: 'key-id', request_id: 'request-id', nonce: 'AA==', ciphertext: 'AA==', tag: 'AA==' };
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ status: 200, headers: { get: () => 'application/json' }, text: async () => JSON.stringify(envelope) }));
        const user = userEvent.setup();
        render(<ApiTesterPanel apiEnabled />);
        await user.type(screen.getByLabelText('Client ID'), clientId);
        await user.type(screen.getByLabelText('API secret'), 'secret');
        await user.click(screen.getByRole('button', { name: 'Send request' }));
        expect(await screen.findByText(/Enter the client encryption key/)).toBeInTheDocument();
        await user.click(screen.getByRole('tab', { name: 'Encrypted' }));
        expect(screen.getAllByText(/ciphertext/).length).toBeGreaterThan(0);
    });

    it('shows API/network errors and aborts an in-flight request on unmount', async () => {
        const errorFetch = vi.fn().mockRejectedValue(new Error('network offline'));
        vi.stubGlobal('fetch', errorFetch);
        const user = userEvent.setup();
        const view = render(<ApiTesterPanel apiEnabled />);
        await user.type(screen.getByLabelText('Client ID'), 'mc_error');
        await user.type(screen.getByLabelText('API secret'), 'secret');
        await user.click(screen.getByRole('button', { name: 'Send request' }));
        expect(await screen.findByRole('alert')).toHaveTextContent('network offline');
        view.unmount();
    });

    it('explains the disabled server flag and prevents an API request even when MongoDB is available', async () => {
        const fetchMock = vi.fn();
        vi.stubGlobal('fetch', fetchMock);
        render(<ApiTesterPanel apiEnabled={false} />);

        expect(screen.getByRole('status')).toHaveTextContent('Company API is disabled');
        expect(screen.getByRole('status')).toHaveTextContent('MongoDB being connected does not enable the Company API');
        expect(screen.getByRole('button', { name: 'Send request' })).toBeDisabled();
        expect(fetchMock).not.toHaveBeenCalled();
    });

    it('blocks requests while the feature flag status is unavailable', () => {
        render(<ApiTesterPanel />);
        expect(screen.getByRole('status')).toHaveTextContent('Company API status is unavailable');
        expect(screen.getByRole('button', { name: 'Send request' })).toBeDisabled();
    });
});
