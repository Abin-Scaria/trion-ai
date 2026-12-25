import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

const backendPort = Number(process.env.TRION_BACKEND_PORT ?? 8000)
if (!Number.isInteger(backendPort) || backendPort < 1 || backendPort > 65535) {
  throw new Error('TRION_BACKEND_PORT must be a valid local TCP port.')
}
const backend = { target: 'http://127.0.0.1:' + backendPort, changeOrigin: true }

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    cors: false,
    fs: { deny: ['.env', '.env.*', '*.{crt,pem,key,sqlite,sqlite3,sqlite3-wal,sqlite3-shm}', '**/.git/**', '**/data/**'] },
    proxy: { '/health': backend, '/api/v1': backend },
  },
  preview: { host: '127.0.0.1', port: 4173, strictPort: true, cors: false },
})
