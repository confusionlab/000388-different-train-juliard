import { defineConfig } from 'vite';
import { resolve } from 'node:path';
import basicSsl from '@vitejs/plugin-basic-ssl';
import vrLog from './tools/vr/vite-vrlog.js';

const page = (f) => resolve(import.meta.dirname, f);

// `vite --mode https` serves over HTTPS (self-signed) so Quest 3 / Vision Pro
// browsers on the LAN get a secure context, which WebXR requires.
// `vite build --mode site` builds the public website (Vercel): the report and the two live demos only, with no
// public/ folder; the large media come from Vercel Blob (VITE_ASSET_BASE in .env.site, see docs/SITE.md).
export default defineConfig(({ mode }) => ({
  plugins: [vrLog(), ...(mode === 'https' ? [basicSsl({ name: 'different-trains-vr' })] : [])],
  publicDir: mode === 'site' ? false : 'public',
  // scratch output (.work) and builds must not be watched: locked files there crash the dev server on Windows
  server: { watch: { ignored: ['**/.work/**', '**/dist/**'] } },
  build: {
    target: 'es2022', // Quest Browser + visionOS Safari support top-level await
    rollupOptions: {
      input: mode === 'site'
        ? { main: page('index.html'), vr: page('vr.html'), train: page('train.html') }
        : {
            main: page('index.html'),
            carriage: page('carriage.html'),
            vr: page('vr.html'),
            compare: page('compare.html'),
            train: page('train.html'),
          },
    },
  },
}));
