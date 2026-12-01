
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': 'http://localhost:8000'
    }
  },
  preview: {
    host: '0.0.0.0',
    port: 8080,
    strictPort: true,
    proxy: {},
    allowedHosts: [
      'front-production-81813213.up.railway.app',
      'front-production-acd6da68.up.railway.app'
    ]
  }
})
