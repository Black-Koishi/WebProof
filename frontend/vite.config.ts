import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// API 服务地址（后端 uvicorn backend.api:app --port 8010）
const API_BASE = process.env.VITE_API_BASE ?? 'http://localhost:8010'

export default defineConfig({
  plugins: [react()],
  server: { port: 5173 },
  define: { __API_BASE__: JSON.stringify(API_BASE) },
})
