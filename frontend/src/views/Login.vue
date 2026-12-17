<template>
  <div class="login-page">
    <!-- 动态背景装饰 -->
    <div class="bg-decoration">
      <div class="bg-orb bg-orb-1"></div>
      <div class="bg-orb bg-orb-2"></div>
      <div class="bg-orb bg-orb-3"></div>
      <div class="bg-grid"></div>
    </div>

    <div class="login-container">
      <!-- 左侧品牌区 -->
      <div class="login-brand">
        <div class="brand-content">
          <div class="brand-logo-wrap">
            <div class="brand-logo">
              <DeploymentUnitOutlined />
            </div>
          </div>
          <h1 class="brand-title">醒巡引擎</h1>
          <p class="brand-subtitle">Asset Security Monitoring Platform</p>
          <div class="brand-features">
            <div class="feature-item">
              <CheckCircleOutlined class="feature-icon" />
              <span>资产自动发现与持续监测</span>
            </div>
            <div class="feature-item">
              <CheckCircleOutlined class="feature-icon" />
              <span>多维度漏洞检测与分析</span>
            </div>
            <div class="feature-item">
              <CheckCircleOutlined class="feature-icon" />
              <span>实时态势感知与风险预警</span>
            </div>
          </div>
        </div>
      </div>

      <!-- 右侧登录表单 -->
      <div class="login-form-wrap">
        <div class="login-form-card">
          <div class="form-header">
            <span class="form-kicker">安全运营中心</span>
            <h2 class="form-title">欢迎登录</h2>
            <p class="form-desc">请输入您的账号和密码以继续</p>
          </div>
          <a-form :model="formState" layout="vertical" @finish="onFinish" @submit.prevent>
            <a-form-item label="账号" name="username" :rules="[{ required: true, message: '请输入账号!' }]">
              <a-input
                v-model:value="formState.username"
                placeholder="请输入账号"
                size="large"
                allow-clear
                class="login-input"
              >
                <template #prefix>
                  <UserOutlined style="color: #94a3b8;" />
                </template>
              </a-input>
            </a-form-item>

            <a-form-item label="密码" name="password" :rules="[{ required: true, message: '请输入密码!' }]">
              <a-input-password
                v-model:value="formState.password"
                placeholder="请输入密码"
                size="large"
                class="login-input"
              >
                <template #prefix>
                  <LockOutlined style="color: #94a3b8;" />
                </template>
              </a-input-password>
            </a-form-item>

            <a-form-item style="margin-top: 8px; margin-bottom: 28px;">
              <a-button
                type="primary"
                html-type="submit"
                block
                size="large"
                :loading="loading"
                class="login-btn"
              >
                {{ loading ? '登录中...' : '登 录' }}
              </a-button>
            </a-form-item>
          </a-form>
          <div class="form-footer">
            <span>醒巡引擎 · 资产安全工作台</span>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { reactive, ref } from 'vue';
import { useRouter } from 'vue-router';
import request from '../utils/request';
import { DeploymentUnitOutlined, UserOutlined, LockOutlined, CheckCircleOutlined } from '@ant-design/icons-vue';

const router = useRouter();
const loading = ref(false);

const formState = reactive({
  username: 'admin',
  password: '',
});

const onFinish = async (values) => {
  loading.value = true;
  try {
    const loginRes = await request.post('/api/user/login', {
      username: values.username,
      password: values.password
    });

    if (loginRes.code === 200) {
      localStorage.setItem('userInfo', JSON.stringify({
        username: loginRes.data.username
      }));
      router.push('/');
    } else if (loginRes.code === 401) {
      alert('登录失败：账号或密码错误！');
    } else {
      alert('登录失败：' + (loginRes.message || '未知错误'));
    }
  } catch (error) {
    console.error('登录请求抛出异常:', error.message);
    if (error.message !== '未登录或会话已失效') {
      alert('真正的网络请求失败，请检查控制台。');
    }
  } finally {
    loading.value = false;
  }
};
</script>

<style scoped>
/* ========== 页面容器 ========== */
.login-page {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  background: #f8fafc;
  position: relative;
  overflow: hidden;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
}

/* ========== 背景装饰 ========== */
.bg-decoration {
  position: absolute;
  inset: 0;
  overflow: hidden;
  pointer-events: none;
}
.bg-grid {
  position: absolute;
  inset: 0;
  background-image:
    linear-gradient(rgba(148,163,184,.06) 1px, transparent 1px),
    linear-gradient(90deg, rgba(148,163,184,.06) 1px, transparent 1px);
  background-size: 48px 48px;
}
.bg-orb {
  position: absolute;
  border-radius: 50%;
  filter: blur(80px);
  opacity: .5;
  animation: orb-float 12s ease-in-out infinite;
}
.bg-orb-1 {
  width: 500px; height: 500px;
  background: radial-gradient(circle, rgba(20,184,166,.18), transparent 70%);
  top: -120px; left: -100px;
}
.bg-orb-2 {
  width: 400px; height: 400px;
  background: radial-gradient(circle, rgba(59,130,246,.14), transparent 70%);
  bottom: -80px; right: -60px;
  animation-delay: -4s;
  animation-duration: 15s;
}
.bg-orb-3 {
  width: 260px; height: 260px;
  background: radial-gradient(circle, rgba(99,102,241,.12), transparent 70%);
  top: 40%; left: 55%;
  animation-delay: -8s;
  animation-duration: 18s;
}
@keyframes orb-float {
  0%, 100% { transform: translate(0, 0) scale(1); }
  33% { transform: translate(30px, -20px) scale(1.05); }
  66% { transform: translate(-20px, 15px) scale(.95); }
}

/* ========== 主容器 ========== */
.login-container {
  display: flex;
  width: 960px;
  max-width: 94vw;
  min-height: 560px;
  background: #ffffff;
  border-radius: 24px;
  box-shadow: 0 25px 60px rgba(15,23,42,.10), 0 8px 20px rgba(15,23,42,.06);
  overflow: hidden;
  position: relative;
  z-index: 1;
}

/* ========== 左侧品牌区 ========== */
.login-brand {
  flex: 1;
  background: linear-gradient(160deg, #0f1419 0%, #1a2744 60%, #0f766e 100%);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 48px 40px;
  position: relative;
  overflow: hidden;
}
.login-brand::before {
  content: '';
  position: absolute;
  width: 300px; height: 300px;
  border-radius: 50%;
  background: radial-gradient(circle, rgba(20,184,166,.2), transparent 70%);
  top: -60px; right: -60px;
}
.login-brand::after {
  content: '';
  position: absolute;
  width: 200px; height: 200px;
  border-radius: 50%;
  background: radial-gradient(circle, rgba(59,130,246,.15), transparent 70%);
  bottom: -40px; left: -40px;
}
.brand-content {
  position: relative;
  z-index: 1;
  color: #fff;
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  gap: 20px;
}
.brand-logo-wrap {
  width: 72px; height: 72px;
  border-radius: 20px;
  background: linear-gradient(135deg, #14b8a6, #0f766e);
  display: flex;
  align-items: center;
  justify-content: center;
  box-shadow: 0 8px 24px rgba(20,184,166,.35);
  animation: logo-glow 3s ease-in-out infinite;
}
@keyframes logo-glow {
  0%, 100% { box-shadow: 0 8px 24px rgba(20,184,166,.35); }
  50% { box-shadow: 0 8px 36px rgba(20,184,166,.55), 0 0 60px rgba(20,184,166,.15); }
}
.brand-logo { font-size: 34px; color: #fff; }
.brand-title {
  font-size: 28px;
  font-weight: 800;
  letter-spacing: .06em;
  margin: 0;
  background: linear-gradient(135deg, #f8fafc, #94a3b8);
  -webkit-background-clip: text;
  -webkit-text-fill-color: transparent;
  background-clip: text;
}
.brand-subtitle {
  font-size: 11px;
  letter-spacing: .14em;
  text-transform: uppercase;
  color: rgba(148,163,184,.7);
  margin: 0;
}
.brand-features {
  display: flex;
  flex-direction: column;
  gap: 14px;
  margin-top: 12px;
}
.feature-item {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 13px;
  color: rgba(248,250,252,.75);
  text-align: left;
  padding: 8px 16px;
  border-radius: 10px;
  background: rgba(255,255,255,.05);
  border: 1px solid rgba(255,255,255,.06);
  backdrop-filter: blur(4px);
  transition: all .2s ease;
}
.feature-item:hover {
  background: rgba(255,255,255,.09);
  color: rgba(248,250,252,.95);
  transform: translateX(4px);
}
.feature-icon { color: #14b8a6; font-size: 14px; flex-shrink: 0; }

/* ========== 右侧登录表单 ========== */
.login-form-wrap {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 48px 44px;
  background: #ffffff;
}
.login-form-card {
  width: 100%;
  max-width: 340px;
}
.form-header { margin-bottom: 32px; }
.form-kicker {
  display: block;
  font-size: 11px;
  font-weight: 600;
  letter-spacing: .1em;
  text-transform: uppercase;
  color: #0f766e;
  margin-bottom: 8px;
}
.form-title {
  font-size: 26px;
  font-weight: 800;
  color: #0f1419;
  letter-spacing: -0.02em;
  margin: 0 0 6px;
}
.form-desc {
  font-size: 13px;
  color: #94a3b8;
  margin: 0;
}

/* Ant Form 覆盖 */
.login-form-card :deep(.ant-form-item) { margin-bottom: 20px; }
.login-form-card :deep(.ant-form-item-label > label) {
  font-size: 13px;
  font-weight: 600;
  color: #374151;
}
.login-input :deep(.ant-input),
.login-input :deep(.ant-input-password) {
  border-radius: 10px;
  border-color: #e5e7eb;
  height: 46px;
  font-size: 14px;
  transition: all .2s ease;
}
.login-input :deep(.ant-input:focus),
.login-input :deep(.ant-input-focused) {
  border-color: #14b8a6;
  box-shadow: 0 0 0 3px rgba(20,184,166,.10);
}
.login-input :deep(.ant-input-prefix) { color: #94a3b8; margin-right: 8px; }

.login-btn {
  height: 48px !important;
  border-radius: 12px !important;
  font-size: 15px !important;
  font-weight: 700 !important;
  letter-spacing: .06em !important;
  background: linear-gradient(135deg, #0f766e, #14b8a6) !important;
  border: none !important;
  box-shadow: 0 4px 16px rgba(15,118,110,.30) !important;
  transition: all .25s ease !important;
}
.login-btn:hover {
  transform: translateY(-2px);
  box-shadow: 0 8px 28px rgba(15,118,110,.40) !important;
}
.login-btn:active { transform: translateY(0); }

.form-footer {
  text-align: center;
  margin-top: 28px;
  font-size: 11px;
  color: #cbd5e1;
  letter-spacing: .06em;
}

/* ========== 响应式 ========== */
@media (max-width: 768px) {
  .login-container { flex-direction: column; max-width: 96vw; min-height: auto; border-radius: 20px; }
  .login-brand { padding: 36px 28px; min-height: 240px; }
  .brand-features { display: none; }
  .login-form-wrap { padding: 36px 28px; }
  .form-title { font-size: 22px; }
}
@media (prefers-reduced-motion: reduce) {
  .bg-orb, .brand-logo-wrap { animation: none; }
  .feature-item, .login-btn, .brand-logo-wrap { transition: none; }
  .feature-item:hover { transform: none; }
  .login-btn:hover { transform: none; }
}
</style>
