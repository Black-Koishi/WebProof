import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// API 服务地址：默认同源（构建产物部署到任意地址都请求相对路径 /api）。
// 本地开发由 vite proxy 转发到后端 8010；如需独立 API 域名，构建时设 VITE_API_BASE。
const API_BASE = process.env.VITE_API_BASE ?? ''

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': 'http://localhost:8010',
      '/screenshots': 'http://localhost:8010',
    },
  },
  define: { __API_BASE__: JSON.stringify(API_BASE) },
})
