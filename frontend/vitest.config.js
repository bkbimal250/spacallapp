import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';

export default defineConfig({
    plugins: [react()],
    test: {
        environment: 'jsdom',
        setupFiles: ['./src/modules/internal-api/tests/setup.js'],
        include: ['src/modules/internal-api/**/*.test.{js,jsx}', 'src/modules/cmfeedback/**/*.test.{js,jsx}'],
        clearMocks: true,
    },
});
