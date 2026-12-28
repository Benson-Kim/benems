import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import path from 'path'

const apiTarget = process.env.VITE_DEV_PROXY_TARGET ?? 'http://127.0.0.1:8000'

// The API is reached through the dev server so the browser only ever talks to one origin
const apiProxy = {
  '/api': { target: apiTarget },
  '/health': { target: apiTarget },
  '/ws': { target: process.env.VITE_DEV_SOCKET_TARGET ?? apiTarget, ws: true },
}

const localHosts = ['127.0.0.1', 'localhost']

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    // Loopback only, so the dev server is never reachable from the network
    host: '127.0.0.1',
    strictPort: true,
    proxy: apiProxy,
    cors: false,
    allowedHosts: localHosts,
    // Setting deny replaces the built-in list rather than adding to it, so every built-in entry is repeated here
    fs: { strict: true, deny: ['.env', '.env.*', '*.{crt,pem,key,p12,pfx,cer,der}', '.npmrc', '.yarnrc.yml', '**/.git/**'] },
  },
  preview: {
    host: '127.0.0.1',
    strictPort: true,
    cors: false,
    allowedHosts: localHosts,
    headers: {
      // The same policy as the server. React applies style props through the style object, which it
      // allows; only style attributes written into markup are refused, and the app writes none
      'Content-Security-Policy': [
        "default-src 'self'",
        "script-src 'self'",
        "worker-src 'self'",
        "media-src 'self' blob:",
        "img-src 'self' blob:",
        "font-src 'self'",
        "style-src 'self'",
        "style-src-attr 'none'",
        "connect-src 'self' wss://rtc.localhost https://rtc.localhost",
        "frame-src 'none'",
        "frame-ancestors 'none'",
        "base-uri 'none'",
        "form-action 'self'",
        "object-src 'none'",
        "require-trusted-types-for 'script'",
        'trusted-types benems-ui',
      ].join('; '),
      'Cross-Origin-Opener-Policy': 'same-origin',
      'Cross-Origin-Embedder-Policy': 'credentialless',
      'Cross-Origin-Resource-Policy': 'same-origin',
      'X-Frame-Options': 'DENY',
      'X-Content-Type-Options': 'nosniff',
      'Referrer-Policy': 'same-origin',
      'Cache-Control': 'no-store, private',
    },
  },
  // The only format in which a worker may share code with other files
  worker: { format: 'es' },
  build: {
    sourcemap: false,
    // Libraries change far less often than the app, so a release does not make people download them again
    rolldownOptions: {
      output: {
        codeSplitting: {
          groups: [
            { name: 'react', test: /node_modules[\\/](?:\.pnpm[\\/][^\\/]+[\\/]node_modules[\\/])?(?:react|react-dom|react-router|react-router-dom|scheduler)[\\/]/, priority: 2 },
            // Large, and only of use to somebody in a call
            { name: 'media', test: /node_modules[\\/](?:\.pnpm[\\/][^\\/]+[\\/]node_modules[\\/])?(?:livekit-client|@livekit)[\\/]/, priority: 2 },
            // Large, and only of use to somebody who writes a survey
            { name: 'editor', test: /node_modules[\\/](?:\.pnpm[\\/][^\\/]+[\\/]node_modules[\\/])?(?:@tiptap|prosemirror-[a-z-]+|linkifyjs|orderedmap|rope-sequence|w3c-keyname)[\\/]/, priority: 2 },
            { name: 'vendor', test: /node_modules[\\/]/, priority: 1 },
          ],
        },
      },
    },
  },
  resolve: {
    alias: {
      '@': path.resolve(import.meta.dirname, './src'),
    },
  },
})
