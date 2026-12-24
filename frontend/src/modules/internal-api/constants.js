export const MANAGEMENT_BASE = '/api/admin/internal-api/';

export const API_ENDPOINTS = [
    { id: 'countries', path: 'countries/', category: 'Locations', methods: 'GET', description: 'List countries available to the client.', filters: {} },
    { id: 'states', path: 'states/', category: 'Locations', methods: 'GET', description: 'List states in selected countries.', filters: { locations: ['country_id'] } },
    { id: 'cities', path: 'cities/', category: 'Locations', methods: 'GET', description: 'List cities in selected states.', filters: { locations: ['state_id'] } },
    { id: 'areas', path: 'areas/', category: 'Locations', methods: 'GET', description: 'List areas in selected cities.', filters: { locations: ['city_id'] } },
    { id: 'branches', path: 'branches/', category: 'Locations', methods: 'GET', description: 'List active branches in selected locations.', filters: { locations: ['country_id', 'state_id', 'city_id', 'area_id'] } },
    { id: 'call-logs', path: 'call-logs/', category: 'Call data', methods: 'GET', description: 'Browse call records visible to this API client.', filters: { locations: ['country_id', 'state_id', 'city_id', 'area_id', 'branch_id'], callType: true, phone: true, date: true, pagination: true } },
    { id: 'call-logs-summary', path: 'call-logs/summary/', category: 'Call data', methods: 'GET', description: 'Summarize calls and duration by call type.', filters: { locations: ['country_id', 'state_id', 'city_id', 'area_id', 'branch_id'], callType: true, phone: true, date: true } },
    { id: 'unique-numbers', path: 'unique-numbers/', category: 'Call data', methods: 'GET', description: 'List unique caller totals, optionally filtered to one international phone number.', filters: { locations: ['country_id', 'state_id', 'city_id', 'area_id', 'branch_id'], callType: true, phone: true, date: true, pagination: true } },
    { id: 'unique-numbers-history', path: 'unique-numbers/history/', category: 'Call data', methods: 'GET', description: 'List call history for one international phone number.', filters: { locations: ['country_id', 'state_id', 'city_id', 'area_id', 'branch_id'], callType: true, phone: true, phoneRequired: true, date: true, pagination: true } },
    { id: 'analytics-daily', path: 'analytics/daily/', category: 'Analytics', methods: 'GET', description: 'Return daily call totals for the selected date range.', filters: { locations: ['country_id', 'state_id', 'city_id', 'area_id', 'branch_id'], callType: true, phone: true, date: true } },
    { id: 'search', path: 'search/', category: 'Discovery', methods: 'GET', description: 'Search calls, branches, and locations by name or international phone prefix.', filters: { locations: ['country_id', 'state_id', 'city_id', 'area_id', 'branch_id'], callType: true, search: true, category: true, date: true, pagination: true } },
    { id: 'health', path: 'health/', category: 'System', methods: 'GET', description: 'Check company API and PostgreSQL reachability.', filters: {} },
];

export const DATE_PRESETS = ['today', 'yesterday', 'last_7_days', 'last_30_days', 'this_week', 'last_week', 'this_month', 'last_month', 'custom'];

export const EXAMPLES = {
    cURL: `curl -H 'X-Client-ID: CLIENT_ID' -H 'X-API-Secret: API_SECRET' 'https://api.example.com/api/internal/v1/call-logs/?date_filter=today&page_size=50'`,
    Python: `import base64, json\nfrom cryptography.hazmat.primitives.ciphers.aead import AESGCM\n\nenvelope = response.json()\naad = f"1:{client_id}:{envelope['key_id']}:{envelope['request_id']}:{response.status_code}".encode()\nplaintext = AESGCM(base64.b64decode(client_key_base64)).decrypt(\n    base64.b64decode(envelope['nonce']),\n    base64.b64decode(envelope['ciphertext']) + base64.b64decode(envelope['tag']), aad)\ndata = json.loads(plaintext)`,
    JavaScript: `const envelope = await response.json();\nconst keyBytes = Uint8Array.from(atob(clientKeyBase64), c => c.charCodeAt(0));\nconst key = await crypto.subtle.importKey('raw', keyBytes, 'AES-GCM', false, ['decrypt']);\nconst b64 = value => Uint8Array.from(atob(value), c => c.charCodeAt(0));\nconst combined = new Uint8Array([...b64(envelope.ciphertext), ...b64(envelope.tag)]);\nconst aad = new TextEncoder().encode('1:' + clientId + ':' + envelope.key_id + ':' + envelope.request_id + ':' + response.status);\nconst plaintext = await crypto.subtle.decrypt({ name: 'AES-GCM', iv: b64(envelope.nonce), additionalData: aad, tagLength: 128 }, key, combined);\nconst data = JSON.parse(new TextDecoder().decode(plaintext));`,
};
