import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath, URL } from 'node:url'
import viteCompression from 'vite-plugin-compression'
import Components from 'unplugin-vue-components/vite';
import { AntDesignVueResolver } from 'unplugin-vue-components/resolvers';
import AutoImport from 'unplugin-auto-import/vite';

// https://vite.dev/config/
export default defineConfig(({ command }) => {
  // 动态加载 API 反代目标。
  const apiTarget = process.env.VITE_API_TARGET || 'http://127.0.0.1:5001';
  console.log(`📡 API 转发目标设置为: ${apiTarget}`);

  return {
    plugins: [
      vue(),
      AutoImport({
        imports: ['vue', 'vue-router'],
        resolvers: [AntDesignVueResolver()],
      }),
      Components({
        resolvers: [
          AntDesignVueResolver({
            importStyle: false, // css in js
          }),
        ],
      }),
      viteCompression({
        verbose: true,
        disable: false,
        threshold: 10240, // only compress files larger than 10k
        algorithm: 'gzip',
        ext: '.gz',
      })
    ],

    // 生产环境移除 console.log 和 debugger，提升运行性能
    esbuild: {
      drop: command === 'build' ? ['console', 'debugger'] : [],
    },

    resolve: {
      alias: {
        '@': fileURLToPath(new URL('./src', import.meta.url))
      }
    },

    server: {
      host: '0.0.0.0', // 允许局域网访问
      proxy: {
        // 当您请求 /api/user/login 时，Vite 会自动帮您把请求转发给后端
        '/api' : {
          target: apiTarget,
          changeOrigin: true,
        }
      }
    },

    // 打包优化配置
    build: {
      chunkSizeWarningLimit: 2000,
      rollupOptions: {
        output: {
          manualChunks(id) {
            if (id.includes('node_modules')) {
              if (id.includes('echarts')) {
                return 'echarts';
              }
              if (id.includes('ant-design-vue') || id.includes('@ant-design')) {
                return 'ant-design-vue';
              }
              if (id.includes('vue') || id.includes('vue-router')) {
                return 'vue-vendor';
              }
              return 'vendor';
            }
          }
        }
      }
    }
  }
})
