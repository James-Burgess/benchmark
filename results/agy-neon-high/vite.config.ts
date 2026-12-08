import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const ollamaTarget = process.env.OLLAMA_HOST || 'http://127.0.0.1:11434';

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api/ollama': {
        target: ollamaTarget,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api\/ollama/, ''),
        configure: (proxy) => {
          proxy.on('proxyRes', (proxyRes) => {
            // Ensure NDJSON streams flush immediately without buffering
            if (proxyRes.headers['content-type']?.includes('ndjson')) {
              proxyRes.headers['cache-control'] = 'no-cache';
              proxyRes.headers['x-accel-buffering'] = 'no';
            }
          });
        },
      },
    },
  },
});
