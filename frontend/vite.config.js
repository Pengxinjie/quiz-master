import { defineConfig } from 'vite';
import vue from '@vitejs/plugin-vue';

// 开发时 /api 代理到后端 8000；构建产物由后端静态托管（base: './' 便于任意路径部署）
export default defineConfig({
  base: './',
  plugins: [vue()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: process.env.QB_API_TARGET || 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: 'dist',
    assetsDir: 'assets',
    chunkSizeWarningLimit: 900,
  },
});
