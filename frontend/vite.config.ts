import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import type { Plugin } from 'vite';

/** Writes precache.json (every built JS/CSS/font chunk) so the service worker can make lazy pages work offline. */
function precacheManifest(): Plugin {
  return {
    name: 'asha-precache',
    apply: 'build',
    generateBundle(_o, bundle) {
      const files = Object.keys(bundle).filter((f) => /\.(js|css|woff2)$/.test(f) && !/latin-ext|cyrillic|greek|vietnamese/.test(f) && !/index\.esm/.test(f)); // Firebase SDK is skipped: only needed online, saves data on slow links
      this.emitFile({ type: 'asset', fileName: 'precache.json', source: JSON.stringify(files.map((f) => './' + f)) });
    },
  };
}

// Hostnames used by HTTPS tunnels, so a phone can open the app:
// VS Code port forwarding (dev tunnels), ngrok, Cloudflare quick tunnels, localtunnel.
// Vite blocks unknown hostnames by default (403 "This host is not allowed").
const tunnelHosts = ['.devtunnels.ms', '.ngrok-free.app', '.ngrok.app', '.ngrok.io', '.trycloudflare.com', '.loca.lt'];

// base './' keeps asset paths relative so the built app can be hosted from any sub-path.
export default defineConfig({
  base: './',
  plugins: [react(), precacheManifest()],
  server: { port: 5173, host: true, allowedHosts: tunnelHosts },
  preview: { port: 4173, host: true, allowedHosts: tunnelHosts },
  test: {
    environment: 'node',
    include: ['src/**/*.test.ts'],
  },
} as any);
