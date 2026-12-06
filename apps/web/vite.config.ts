import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

export default defineConfig(({ mode }) => ({
  define: {
    __VITE_DEMO_MODE__: JSON.stringify(mode === 'demo'),
  },
  assetsInclude: ['**/*.glb'],
  plugins: [react(), tailwindcss()],
  worker: {
    format: 'es',
  },
  server: {
    port: 5173,
    host: '127.0.0.1',
    headers: {
      'Cross-Origin-Opener-Policy': 'same-origin',
      'Cross-Origin-Embedder-Policy': 'credentialless',
    },
    fs: {
      allow: ['../..'],
    },
    proxy: {
      '/v1': 'http://127.0.0.1:8777',
    },
  },
  preview: {
    headers: {
      'Cross-Origin-Opener-Policy': 'same-origin',
      'Cross-Origin-Embedder-Policy': 'credentialless',
    },
  },
  build: {
    outDir: mode === 'demo' ? 'dist-demo' : 'dist',
    sourcemap: false,
    chunkSizeWarningLimit: 560,
    rollupOptions: {
      input: mode === 'demo'
        ? { index: fileURLToPath(new URL('./demo.html', import.meta.url)) }
        : undefined,
      output: {
        manualChunks: {
          'react-vendor': ['react', 'react-dom', 'react-router-dom'],
          'three-vendor': ['three'],
          'echarts-core': ['echarts/core', 'echarts/renderers'],
          'echarts-charts': ['echarts/charts'],
          'echarts-components': ['echarts/components'],
        },
      },
    },
  },
}));
