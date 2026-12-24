import { defineConfig, devices } from '@playwright/test';
import process from 'node:process';

export default defineConfig({
    testDir: './tests/browser',
    use: { baseURL: 'http://127.0.0.1:4173', trace: 'retain-on-failure' },
    projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
    webServer: {
        command: 'npm run dev -- --host 127.0.0.1 --port 4173 --strictPort',
        url: 'http://127.0.0.1:4173/tests/browser/dashboard.html',
        reuseExistingServer: !process.env.CI,
        timeout: 30_000,
    },
});
