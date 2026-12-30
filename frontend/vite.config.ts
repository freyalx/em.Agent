import { defineConfig } from 'vite';
import vue from '@vitejs/plugin-vue';

const target = process.env.EM_API_TARGET || 'http://127.0.0.1:8000';
const proxy = { '/api': { target, changeOrigin: true }, '/health': { target, changeOrigin: true } };
export default defineConfig({
  plugins: [vue()],
  server: { host: '127.0.0.1', proxy },
  preview: { host: '127.0.0.1', proxy },
});
