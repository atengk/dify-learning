/**
 * Vite 开发代理配置（将 /bff/* 转发至 FastAPI BFF 代理，避免浏览器跨域并保障零密钥暴露）
 *
 * @author Ateng
 * @since 2026-12-11
 */

import { defineConfig, loadEnv } from 'vite'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, '.', '')
  const bffTarget = (env.VITE_BFF_TARGET || 'http://127.0.0.1:8080').trim()

  return {
    server: {
      port: 5174,
      proxy: {
        '/bff': {
          target: bffTarget,
          changeOrigin: true,
        },
      },
    },
  }
})
