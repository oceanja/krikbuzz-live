import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// In development the API and WebSocket run on :8000; Vite proxies them so the app uses one origin, as in production.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': 'http://localhost:8000',
      '/ws': { target: 'ws://localhost:8000', ws: true },
    },
  },
})
