import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

function resolveDevPort(): number {
  const raw = process.env.PICKETT_DEV_ORIGIN?.trim();
  if (!raw) {
    return 5173;
  }
  const url = new URL(raw);
  if (
    url.protocol !== 'http:' ||
    url.hostname !== '127.0.0.1' ||
    !url.port ||
    url.username ||
    url.password ||
    url.pathname !== '/' ||
    url.search ||
    url.hash
  ) {
    throw new Error(`Invalid PICKETT_DEV_ORIGIN: ${raw}`);
  }
  return Number(url.port);
}

const devPort = resolveDevPort();
const apiOrigin = process.env.PICKETT_API_ORIGIN?.trim();

export default defineConfig({
  base: '/',
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: devPort,
    strictPort: true,
    cors: false,
    proxy: apiOrigin
      ? {
          '/api/': {
            target: apiOrigin,
            changeOrigin: true,
            configure(proxy) {
              proxy.on('proxyRes', (proxyRes) => {
                const ct = String(proxyRes.headers['content-type'] ?? '');
                if (ct.includes('text/event-stream')) {
                  proxyRes.headers['cache-control'] = 'no-cache, no-transform';
                  proxyRes.headers['x-accel-buffering'] = 'no';
                }
              });
            },
          },
        }
      : undefined,
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
  },
});
