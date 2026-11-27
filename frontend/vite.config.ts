import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import basicSsl from '@vitejs/plugin-basic-ssl'

// Dev server chạy HTTPS (điện thoại cần HTTPS để mở camera) và proxy API/WebSocket sang backend.
const backend = process.env.BACKEND_URL ?? 'https://localhost:8443'

export default defineConfig({
  plugins: [react(), basicSsl()],
  server: {
    host: true,
    port: 5173,
    proxy: {
      '/api': { target: backend, changeOrigin: true, secure: false },
      '/ws': { target: backend, ws: true, changeOrigin: true, secure: false },
    },
  },
})
