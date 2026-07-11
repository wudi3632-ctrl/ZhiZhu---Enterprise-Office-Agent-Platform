import { defineConfig } from 'vite';
import vue from '@vitejs/plugin-vue';
import path from 'node:path';
// https://vitejs.dev/config/
export default defineConfig({
    plugins: [vue()],
    resolve: {
        alias: {
            '@': path.resolve(__dirname, 'src'),
        },
    },
    server: {
        port: 3000,
        host: true,
        proxy: {
            // 开发期：所有 /api 请求代理到 FastAPI 后端
            '/api': {
                target: 'http://127.0.0.1:8001',
                changeOrigin: true,
                // SSE 不需要 ws:true；HTTP 流式代理默认不缓冲
            },
        },
    },
});
