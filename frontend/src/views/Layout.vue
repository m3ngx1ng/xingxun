<template>
  <a-layout class="app-shell">
    <button v-if="isMobile && !collapsed" class="nav-backdrop" aria-label="关闭导航" @click="collapsed = true"></button>
    <a-layout-sider v-model:collapsed="collapsed" collapsible :trigger="null" :collapsed-width="isMobile ? 0 : 72" breakpoint="lg" @breakpoint="handleBreakpoint" width="228" class="app-sider" :class="{ 'mobile-sider': isMobile }">
      <div class="logo-container">
        <div class="logo-mark">
          <DeploymentUnitOutlined />
        </div>
        <div v-show="!collapsed" class="logo-copy">
          <span class="logo-text">醒巡引擎</span>
          <span class="logo-caption">Asset Security</span>
        </div>
      </div>

      <a-menu v-model:selectedKeys="selectedKeys" v-model:openKeys="openKeys" theme="dark" mode="inline" class="app-menu" @click="handleMenuClick">
        <a-menu-item key="/agent" class="agent-entry"><RobotOutlined /><span>Agent 指挥台</span></a-menu-item>
        <a-menu-item key="/dashboard"><DashboardOutlined /><span>态势感知</span></a-menu-item>

        <a-sub-menu key="asset">
          <template #title><AppstoreOutlined /><span>资产中心</span></template>
          <a-menu-item key="/icpQuery"><SearchOutlined /><span>企业资产查询</span></a-menu-item>
          <a-menu-item key="/group"><AppstoreOutlined /><span>资产分组</span></a-menu-item>
          <a-menu-item key="/asset-search"><SearchOutlined /><span>资产搜索</span></a-menu-item>
          <a-menu-item key="/assetsMonitor"><DesktopOutlined /><span>资产监控</span></a-menu-item>
        </a-sub-menu>

        <a-sub-menu key="task">
          <template #title><GlobalOutlined /><span>任务与监控</span></template>
          <a-menu-item key="/taskList"><GlobalOutlined /><span>任务管理</span></a-menu-item>
          <a-menu-item key="/planningTasks"><ClockCircleOutlined /><span>计划任务</span></a-menu-item>
          <a-menu-item key="/GitHubTasks/GitHubTasksList"><GithubOutlined /><span>GitHub监控</span></a-menu-item>
        </a-sub-menu>

        <a-sub-menu key="security">
          <template #title><SafetyCertificateOutlined /><span>安全能力</span></template>
          <a-menu-item key="/pocList"><BugOutlined /><span>POC管理</span></a-menu-item>
          <a-menu-item key="/fingerprint"><TagsOutlined /><span>指纹管理</span></a-menu-item>
          <a-menu-item key="/policy"><SettingOutlined /><span>策略配置</span></a-menu-item>
          <a-menu-item key="/toolbox"><ToolOutlined /><span>工具库</span></a-menu-item>
          <a-menu-item key="/plugins"><ApiOutlined /><span>插件管理</span></a-menu-item>
        </a-sub-menu>

        <a-sub-menu key="system">
          <template #title><ControlOutlined /><span>系统</span></template>
          <a-menu-item key="/agentManage"><RobotOutlined /><span>智能体运营</span></a-menu-item>
          <a-menu-item key="/systemSettings"><SettingOutlined /><span>系统设置</span></a-menu-item>
        </a-sub-menu>
      </a-menu>
    </a-layout-sider>

    <a-layout class="app-main">
      <a-layout-header class="app-header">
        <div class="header-left">
          <button class="trigger" type="button" :aria-label="collapsed ? '展开导航' : '收起导航'" :aria-expanded="!collapsed" @click="() => (collapsed = !collapsed)">
            <menu-unfold-outlined v-if="collapsed" /><menu-fold-outlined v-else />
          </button>
          <div class="page-heading">
            <span class="page-kicker">Agent 安全运营</span>
            <span class="page-title">{{ currentPageTitle }}</span>
          </div>
        </div>

        <div class="header-user">
          <a-avatar class="user-avatar" size="small"><template #icon><UserOutlined /></template></a-avatar>
          <span class="user-name">{{ currentUsername }}</span>
          <a-divider type="vertical" />
          <a-button type="text" class="header-action" title="修改密码" @click="showChangePassModal = true">修改密码</a-button>
          <a-button type="text" class="header-action logout-action" title="退出登录" @click="handleLogout"><LogoutOutlined />退出</a-button>
        </div>
      </a-layout-header>

      <a-layout-content class="app-content">
        <a-alert
          v-if="toolboxMissing.length && route.path !== '/toolbox'"
          class="toolbox-banner"
          type="warning"
          show-icon
          :message="'有 ' + toolboxMissing.length + ' 个平台依赖工具未安装：' + toolboxMissing.join('、')"
          description="未安装时相关扫描任务会被拦截。点击前往「工具库」下载安装。"
          @click="router.push('/toolbox')"
        />
        <div class="content-frame" :class="{ 'dashboard-frame': route.path === '/dashboard' }">
          <router-view></router-view>
        </div>
        <div class="app-footer">
          XINGXUN · 资产发现与持续监测
        </div>
      </a-layout-content>
    </a-layout>
  </a-layout>
  <a-modal
      v-model:visible="showChangePassModal"
      title="修改密码"
      @ok="handleChangePass"
      :confirmLoading="isSubmitting"
      @cancel="handleCancelChangePass"
      okText="确认修改"
      cancelText="取消"
  >
    <a-form :model="passForm" :rules="passRules" ref="passFormRef" layout="vertical">
      <a-form-item label="旧密码" name="old_password">
        <a-input-password v-model:value="passForm.old_password" placeholder="请输入旧密码" />
      </a-form-item>
      <a-form-item label="新密码" name="new_password">
        <a-input-password v-model:value="passForm.new_password" placeholder="请输入新密码" />
      </a-form-item>
      <a-form-item label="确认新密码" name="check_password">
        <a-input-password v-model:value="passForm.check_password" placeholder="请再次输入新密码" />
      </a-form-item>
    </a-form>
  </a-modal>
</template>

<script setup>
import { ref,reactive, onMounted, watch, computed } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import request from '@/utils/request';
import { message } from 'ant-design-vue';

import { DashboardOutlined, MenuUnfoldOutlined, MenuFoldOutlined, UserOutlined, LogoutOutlined, GlobalOutlined, SearchOutlined, DesktopOutlined, AppstoreOutlined, SettingOutlined, TagsOutlined, BugOutlined, ClockCircleOutlined, GithubOutlined, EyeOutlined, DeploymentUnitOutlined, ApiOutlined, RobotOutlined, ToolOutlined, SafetyCertificateOutlined, ControlOutlined } from '@ant-design/icons-vue';

const route = useRoute();
const router = useRouter();
const collapsed = ref(false);
const isMobile = ref(false);
const handleBreakpoint = (broken) => {
  isMobile.value = broken;
  collapsed.value = broken;
};
const selectedKeys = ref([route.path]);
// 详情类页面默认折叠，只保留 Agent 与态势感知直达；进入子页面时自动展开所属分组。
const openKeys = ref([]);
const MENU_GROUPS = [
  { key: 'asset', prefixes: ['/icpQuery', '/group', '/asset-search', '/assetsMonitor'] },
  { key: 'task', prefixes: ['/taskList', '/planningTasks', '/GitHub'] },
  { key: 'security', prefixes: ['/pocList', '/fingerprint', '/policy', '/toolbox', '/plugins'] },
  { key: 'system', prefixes: ['/agentManage', '/systemSettings'] }
];

const openGroupOf = (path) => {
  const group = MENU_GROUPS.find((item) => item.prefixes.some((prefix) => path.startsWith(prefix)));
  if (group && !openKeys.value.includes(group.key)) {
    openKeys.value = [...openKeys.value, group.key];
  }
};
const currentUsername = ref('admin');
const toolboxMissing = ref([]);

// 平台依赖工具未安装时全局提示，避免用户下发任务后才被拦截。
const refreshToolbox = async () => {
  try {
    const res = await request.get('/toolbox/');
    toolboxMissing.value = res.code === 200 ? (res.data.summary || {}).missing_required || [] : [];
  } catch (error) {
    toolboxMissing.value = [];
  }
};

onMounted(() => {
  const userInfo = JSON.parse(localStorage.getItem('userInfo') || '{}');
  if (userInfo.username) currentUsername.value = userInfo.username;
  refreshToolbox();
});

const handleMenuClick = (e) => {
  router.push(e.key);
  if (isMobile.value) collapsed.value = true;
};

const handleLogout = async () => {
  try {
    await request.post('/user/logout');
  } catch (error) {
    console.error('退出登录失败:', error);
  } finally {
    localStorage.removeItem('userInfo');
    router.push('/login');
  }
};

watch(() => route.path, (newPath) => {
  refreshToolbox();
  openGroupOf(newPath);
  if (newPath.startsWith('/taskList')) {
    selectedKeys.value = ['/taskList'];
  } else if (newPath.startsWith('/icpQuery')) {
    selectedKeys.value = ['/icpQuery'];
  } else if (newPath.startsWith('/groupAssetsManagement')) {
    selectedKeys.value = ['/group'];
  } else if (newPath.startsWith('/policy')) {
    selectedKeys.value = ['/policy'];
  } else if (newPath.startsWith('/GitHub')) {
    selectedKeys.value = ['/GitHubTasks/GitHubTasksList'];
  } else {
    selectedKeys.value = [newPath];
  }
}, { immediate: true });

const currentPageTitle = computed(() => {
  if (route.path.includes('taskDetail')) return '任务详情';
  if (route.path.includes('icpQuery/assetDetail')) return '企业信息资产详情';
  if (route.path.includes('groupAssetsDetail')) return '资产分组详情';
  if (route.path.includes('policyDetail')) return '策略配置';
  if (route.path.includes('GitHubTasksInfo')) return 'GitHub 任务详情';
  if (route.path.includes('GitHubMonitorInfo')) return 'GitHub 监控详情';
  const titleMap = {
    '/dashboard': '态势感知',
    '/icpQuery': '企业资产查询',
    '/group': '资产分组',
    '/taskList': '任务管理',
    '/asset-search': '资产搜索',
    '/assetsMonitor': '资产监控',
    '/planningTasks': '计划任务',
    '/GitHubTasks/GitHubTasksList': 'GitHub监控',
    '/policy': '策略配置',
    '/pocList': 'POC管理',
    '/fingerprint': '指纹管理',
    '/systemSettings': '系统设置',
    '/plugins': '插件管理',
    '/agent': 'Agent 指挥台',
    '/agentManage': '智能体运营',
    '/toolbox': '工具库',
  };
  return titleMap[route.path] || '醒巡引擎';
});

const showChangePassModal = ref(false);
const isSubmitting = ref(false);
const passFormRef = ref();

const passForm = reactive({
  old_password: '',
  new_password: '',
  check_password: ''
});

const validateCheckPassword = async (_rule, value) => {
  if (value === '') {
    return Promise.reject('请再次输入确认密码');
  } else if (value !== passForm.new_password) {
    return Promise.reject('两次输入的新密码不一致!');
  } else {
    return Promise.resolve();
  }
};

const passRules = {
  old_password: [{ required: true, message: '旧密码不能为空', trigger: 'blur' }],
  new_password: [{ required: true, message: '新密码不能为空', trigger: 'blur' }],
  check_password: [{ required: true, validator: validateCheckPassword, trigger: 'blur' }]
};

const handleChangePass = async () => {
  try {
    await passFormRef.value.validate();
    isSubmitting.value = true;
    const res = await request.post('/user/change_pass', passForm);
    if (res.code === 200) {
      message.success('密码修改成功，请重新登录');
      showChangePassModal.value = false;
      passFormRef.value.resetFields();
      handleLogout();
    } else {
      message.error(res.message || '修改失败');
    }
  } catch (error) {
    console.error('表单校验失败或网络错误:', error);
  } finally {
    isSubmitting.value = false;
  }
};

const handleCancelChangePass = () => {
  passFormRef.value?.resetFields();
};
</script>

<style scoped>
.app-shell { min-height: 100vh; background: var(--xx-bg); }

.app-sider {
  position: sticky !important;
  top: 0;
  align-self: flex-start;
  height: 100vh;
  overflow-y: auto;
  background: var(--xx-navy) !important;
  box-shadow: 4px 0 24px rgba(0, 0, 0, 0.15);
  z-index: 20;
}

.logo-container {
  height: 72px;
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 0 20px;
  border-bottom: 1px solid rgba(255,255,255,.07);
}

.logo-mark {
  width: 36px;
  height: 36px;
  border-radius: 10px;
  background: linear-gradient(135deg, #14b8a6, #0f766e);
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  color: #fff;
  font-size: 18px;
}

.logo-copy { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.logo-text { color: #f8fafc; font-size: 15px; font-weight: 700; letter-spacing: .06em; }
.logo-caption { color: #64748b; font-size: 10px; letter-spacing: .08em; text-transform: uppercase; }

.app-menu { padding: 10px 8px; background: transparent !important; }
.app-menu :deep(.ant-menu-item) {
  height: 40px;
  line-height: 40px;
  margin: 2px 0;
  border-radius: 8px;
  color: #8a9bb5;
  font-size: 13.5px;
}
.app-menu :deep(.ant-menu-item-selected) {
  background: rgba(20, 184, 166, .18) !important;
  color: #5eead4 !important;
}
.app-menu :deep(.ant-menu-item-selected::after) { display: none; }
.app-menu :deep(.ant-menu-item:hover) { color: #f8fafc; background: rgba(255,255,255,.06); }
.app-menu :deep(.ant-menu-submenu-title) {
  height: 40px;
  line-height: 40px;
  margin: 2px 0;
  border-radius: 8px;
  color: #8a9bb5;
  font-size: 13.5px;
}
.app-menu :deep(.ant-menu-submenu-title:hover) { color: #f8fafc; background: rgba(255,255,255,.06); }
.app-menu :deep(.ant-menu-sub) { background: transparent !important; }
.app-menu :deep(.ant-menu-sub .ant-menu-item) { padding-left: 44px !important; font-size: 13px; }
.app-menu :deep(.agent-entry) {
  margin-bottom: 6px;
  background: linear-gradient(135deg, rgba(20, 184, 166, .22), rgba(15, 118, 110, .12));
  color: #5eead4;
  font-weight: 600;
}
.app-menu :deep(.agent-entry:hover) { color: #f8fafc; }

.app-main { min-width: 0; background: var(--xx-bg); }

.app-header {
  height: 64px;
  line-height: normal;
  flex-shrink: 0;
  padding: 0 28px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  background: rgba(255,255,255,.85);
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
  border-bottom: 1px solid var(--xx-border);
  z-index: 10;
}

.header-left, .header-user { display: flex; align-items: center; }

.trigger {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  margin-right: 12px;
  border: 1px solid var(--xx-border);
  border-radius: 8px;
  color: var(--xx-text-muted);
  background: #fff;
  cursor: pointer;
  font-size: 16px;
  transition: all .2s ease;
}
.trigger:hover { color: var(--xx-primary); border-color: var(--xx-primary); }

.page-heading { display: flex; flex-direction: column; gap: 1px; }
.page-kicker { color: var(--xx-text-muted); font-size: 11px; letter-spacing: .08em; }
.page-title { color: var(--xx-text); font-size: 16px; font-weight: 650; letter-spacing: -0.01em; }

.header-user { gap: 6px; color: var(--xx-text); }
.user-avatar { background: linear-gradient(135deg, #14b8a6, #0f766e); }
.user-name { font-size: 13px; font-weight: 600; }
.header-action { color: var(--xx-text-muted); padding: 4px 10px; height: 32px; font-size: 13px; }
.header-action:hover { color: var(--xx-primary) !important; background: #f0fdfa !important; }
.logout-action { display: inline-flex; align-items: center; gap: 5px; }

.app-content { margin: 0; padding: 20px 24px 0; display: flex; flex-direction: column; min-height: calc(100vh - 64px); }

.toolbox-banner { margin-bottom: 14px; cursor: pointer; }

.content-frame {
  flex: 1;
  min-width: 0;
  background: var(--xx-surface);
  border: 1px solid var(--xx-border);
  border-radius: 16px;
  overflow: hidden;
  box-shadow: var(--xx-shadow);
}

.app-footer { padding: 14px 0 18px; text-align: center; color: #94a3b8; font-size: 11px; letter-spacing: .06em; }
.dashboard-frame { border: 0; background: transparent; box-shadow: none; overflow: visible; }

.app-sider::-webkit-scrollbar { width: 4px; }
.app-sider::-webkit-scrollbar-thumb { background: rgba(148, 163, 184, .35); border-radius: 4px; }
.mobile-sider { position: fixed; inset: 0 auto 0 0; height: 100dvh; overflow-y: auto; }
.nav-backdrop { position: fixed; inset: 0; z-index: 15; border: 0; background: rgba(15,23,42,.45); cursor: pointer; }
.trigger:focus-visible { outline: 2px solid var(--xx-primary); outline-offset: 2px; }
.app-menu.ant-menu-inline-collapsed { padding-inline: 0; }
.app-sider :deep(.ant-layout-sider-children) { overflow-x: hidden; }

@media (max-width: 760px) {
  .app-header { padding: 0 16px; }
  .app-content { padding: 16px 12px 0; }
  .page-kicker, .user-name, .app-header :deep(.ant-divider) { display: none; }
  .header-action { padding: 4px 5px; font-size: 12px; }
  .content-frame { border-radius: 12px; }
}
@media (max-width: 480px) {
  .app-header { padding-inline: 12px; gap: 8px; }
  .header-user { gap: 2px; }
  .user-avatar, .page-kicker { display: none; }
  .trigger { margin-right: 8px; }
  .page-title { font-size: 15px; }
}
</style>
