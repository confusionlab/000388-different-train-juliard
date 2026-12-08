import { defineConfig } from 'vite';
import { resolve } from 'node:path';
import basicSsl from '@vitejs/plugin-basic-ssl';
import vrLog from './tools/vr/vite-vrlog.js';

// `vite --mode https` serves over HTTPS (self-signed) so Quest 3 / Vision Pro
// browsers on the LAN get a secure context, which WebXR requires.
export default defineConfig(({ mode }) => ({
  plugins: [vrLog(), ...(mode === 'https' ? [basicSsl({ name: 'different-trains-vr' })] : [])],
  // scratch output (.work) and builds must not be watched: locked files there crash the dev server on Windows
  server: { watch: { ignored: ['**/.work/**', '**/dist/**'] } },
  build: {
    target: 'es2022', // Quest Browser + visionOS Safari support top-level await
    rollupOptions: {
      input: {
        main: resolve(import.meta.dirname, 'index.html'),
        vr: resolve(import.meta.dirname, 'vr.html'),
        compare: resolve(import.meta.dirname, 'compare.html'),
        train: resolve(import.meta.dirname, 'train.html'),
      },
    },
  },
}));
