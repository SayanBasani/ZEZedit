import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const apiPort = process.env.ZEZEDIT_API_PORT || '8000';
const apiTarget = process.env.ZEZEDIT_API_URL || `http://127.0.0.1:${apiPort}`;
const vitePort = Number(process.env.ZEZEDIT_VITE_PORT || 5173);

export default defineConfig({
  plugins: [react()],
  server: {
    host: true, // Listen on all local addresses (both 127.0.0.1 and localhost/IPv6)
    port: vitePort,
    strictPort: true,
    proxy: {
      '/api': {
        target: apiTarget,
        changeOrigin: true,
      },
    },
  },
});
