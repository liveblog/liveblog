import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vitest/config';

const scripts = fileURLToPath(new URL('app/scripts', import.meta.url));

export default defineConfig({
    resolve: {
        // Vite ignores tsconfig `baseUrl`; this maps `liveblog-edit/...` style imports to app/scripts like it does.
        alias: [{ find: /^(liveblog-[\w-]+)(\/.*)?$/, replacement: `${scripts}/$1$2` }],
    },
    test: {
        environment: 'jsdom',
        include: ['app/**/*.test.{ts,tsx}'],
    },
});
