<template>
  <div class="dashboard-page">
    <!-- 顶部标题区 -->
    <div class="page-header">
      <div class="page-header-left">
        <span class="page-header-eyebrow">XINGXUN AGENT</span>
        <h1 class="page-header-title">态势感知</h1>
        <p class="page-header-desc">Agent 驱动的资产发现与风险处置：对话即操作</p>
      </div>
    </div>

    <!-- Agent 主入口 -->
    <section class="agent-hero">
      <div class="hero-body">
        <span class="hero-badge"><RobotOutlined /> Agent 指挥台</span>
        <h2 class="hero-title">说出目标，Agent 去执行</h2>
        <p class="hero-desc">查询资产与任务结果、下发扫描任务、创建资产分组与计划任务；写操作会先生成待确认动作。</p>
        <div class="hero-input">
          <a-textarea v-model:value="agentDraft" :auto-size="{ minRows: 1, maxRows: 4 }"
            placeholder="例如：查一下 example.com 最近的高危漏洞，并下发一次全端口扫描"
            @pressEnter="handleHeroEnter" />
          <a-button type="primary" size="large" class="hero-send" @click="openAgent">
            <SendOutlined /> 下达指令
          </a-button>
        </div>
        <div class="hero-samples">
          <a-tag v-for="item in agentSamples" :key="item" class="hero-chip"
            @click="agentDraft = item">{{ item }}</a-tag>
        </div>
      </div>
    </section>

    <!-- 核心指标卡片 -->
    <div class="metrics-row">
      <!-- 总站点 -->
      <div class="metric-card metric-blue" @click="router.push('/asset-search')">
        <div class="metric-icon-wrap">
          <DatabaseOutlined />
        </div>
        <div class="metric-body">
          <div class="metric-value">{{ stats.total_assets }}</div>
          <div class="metric-label">总站点数量</div>
        </div>
        <div class="metric-badge">点击查看</div>
      </div>

      <!-- 今日动态 -->
      <div class="metric-card metric-green">
        <div class="metric-icon-wrap metric-icon-green">
          <SyncOutlined />
        </div>
        <div class="metric-body">
          <div class="metric-value metric-value-green">{{ stats.today_new_assets }}</div>
          <div class="metric-sub">
            <span>今日新增 <em>{{ stats.today_tasks }}</em> 个任务</span>
          </div>
        </div>
      </div>

      <!-- 风险漏洞 -->
      <div class="metric-card metric-red">
        <div class="metric-icon-wrap metric-icon-red">
          <AlertOutlined />
        </div>
        <div class="metric-body">
          <div class="metric-value metric-value-red">{{ stats.vuln.xingxun_total }}</div>
          <div class="metric-sub">
            <span>内置检测</span>
            <span class="vuln-divider">|</span>
            <span class="vuln-crit" @click.stop="router.push({ path: '/asset-search', query: { tab: 'nuclei_result', vuln_severity: 'critical' } })">严重 {{ stats.vuln.nuclei_critical }}</span>
            <span class="vuln-divider">|</span>
            <span class="vuln-high" @click.stop="router.push({ path: '/asset-search', query: { tab: 'nuclei_result', vuln_severity: 'high' } })">高危 {{ stats.vuln.nuclei_high }}</span>
            <span class="vuln-divider">|</span>
            <span class="vuln-med" @click.stop="router.push({ path: '/asset-search', query: { tab: 'nuclei_result', vuln_severity: 'medium' } })">中危 {{ stats.vuln.nuclei_medium }}</span>
            <span class="vuln-divider">|</span>
            <span class="vuln-low" @click.stop="router.push({ path: '/asset-search', query: { tab: 'nuclei_result', vuln_severity: 'low' } })">低危 {{ stats.vuln.nuclei_low }}</span>
            <span class="vuln-divider">|</span>
            <span class="vuln-agent" title="智能体发现（渗透测试/漏洞挖掘产出，点击进入发现复核）"
              @click.stop="router.push({ path: '/agentManage', query: { tab: 'findings' } })">Agent {{ stats.vuln.agent_total }}</span>
          </div>
        </div>
      </div>

      <!-- GitHub监控 -->
      <div class="metric-card metric-dark" @click="router.push('/GitHubTasks/GitHubTasksList')">
        <div class="metric-icon-wrap metric-icon-dark">
          <GithubOutlined />
        </div>
        <div class="metric-body">
          <div class="metric-value metric-value-dark">{{ stats.github_monitors }}</div>
          <div class="metric-label">GitHub监控仓库</div>
        </div>
        <div class="metric-badge metric-badge-dark">点击查看</div>
      </div>
    </div>

    <!-- 系统状态行 -->
    <div class="sys-row">
      <div class="sys-card">
        <div class="sys-card-header">
          <span class="sys-card-title">系统资源</span>
          <span class="sys-card-live"><span class="live-dot"></span>实时监控</span>
        </div>
        <div class="sys-gauges">
          <div class="gauge-item">
            <a-progress type="dashboard" :percent="sysInfo.cpu_percent" :strokeColor="cpuColor" :width="88" :format="(percent) => percent + '%'" />
            <div class="gauge-label">CPU</div>
          </div>
          <div class="gauge-item">
            <a-progress type="dashboard" :percent="sysInfo.mem_percent" :strokeColor="memColor" :width="88" :format="(percent) => percent + '%'" />
            <div class="gauge-label">内存</div>
          </div>
          <div class="gauge-item">
            <a-progress type="dashboard" :percent="sysInfo.disk_percent" :strokeColor="diskColor" :width="88" :format="(percent) => percent + '%'" />
            <div class="gauge-label">磁盘</div>
          </div>
        </div>
      </div>

      <div class="sys-card celery-card">
        <div class="sys-card-header">
          <span class="sys-card-title">Celery 任务队列</span>
          <a-tag :color="sysInfo.tasks.running > 0 ? 'green' : 'default'" class="celery-tag">
            {{ sysInfo.tasks.running > 0 ? '运行中' : '空闲' }}
          </a-tag>
        </div>
        <div class="celery-stats">
          <div class="celery-stat running">
            <div class="celery-stat-num">{{ sysInfo.tasks.running }}</div>
            <div class="celery-stat-label">运行中</div>
          </div>
          <div class="celery-stat-divider"></div>
          <div class="celery-stat waiting">
            <div class="celery-stat-num">{{ sysInfo.tasks.waiting }}</div>
            <div class="celery-stat-label">等待中</div>
          </div>
          <div class="celery-stat-divider"></div>
          <div class="celery-stat info">
            <div class="celery-stat-num">{{ sysInfo.tasks.running + sysInfo.tasks.waiting }}</div>
            <div class="celery-stat-label">总计</div>
          </div>
        </div>
      </div>
    </div>

    <!-- 图表 + 日志 -->
    <div class="chart-log-row">
      <div class="chart-panel">
        <div class="panel-header">
          <span class="panel-title">近7天站点与风险趋势</span>
          <div class="panel-legend">
            <span class="legend-item"><span class="legend-dot legend-dot-line"></span>新增站点</span>
            <span class="legend-item"><span class="legend-dot legend-dot-bar"></span>漏洞</span>
          </div>
        </div>
        <div ref="chartRef" class="chart-container"></div>
      </div>

      <div class="log-panel">
        <div class="panel-header">
          <span class="panel-title">最新系统动态</span>
          <a-button type="link" size="small" class="panel-action-btn" @click="openLogHistory">历史记录</a-button>
        </div>
        <div class="log-list">
          <div v-for="(log, index) in logs" :key="index" class="log-item clickable-log" @click="showLogDetail(log)">
            <span class="log-time">{{ log.create_time }}</span>
            <a-tag :color="getLogColor(log.level)" class="log-tag">{{ log.level }}</a-tag>
            <span class="log-title">{{ log.title || (log.level === 'error' ? '异常' : '通知') }}</span>
            <span class="log-msg">{{ log.message }}</span>
          </div>
          <a-empty v-if="logs.length === 0" description="暂无系统动态" class="log-empty" />
        </div>
      </div>
    </div>

    <!-- 日志详情弹窗 -->
    <a-modal
      v-model:visible="isLogModalVisible"
      title="系统动态详情"
      :footer="null"
      width="600px"
      :zIndex="1100"
      class="detail-modal"
    >
      <div v-if="currentLog" class="log-detail-content">
        <p><strong>【级别】</strong> <a-tag :color="getLogColor(currentLog.level)">{{ currentLog.level }}</a-tag></p>
        <p><strong>【时间】</strong> {{ currentLog.create_time }}</p>
        <p><strong>【标题】</strong> {{ currentLog.title || (currentLog.level === 'error' ? '异常' : '通知') }}</p>
        <p><strong>【日志范围】</strong> {{ currentLog.task_id && currentLog.task_id !== 'global' ? '任务日志' : '系统日志' }}</p>
        <p v-if="currentLog.task_id && currentLog.task_id !== 'global'"><strong>【任务ID】</strong> <code>{{ currentLog.task_id }}</code></p>
        <p v-if="currentLog.raw_title || currentLog.module"><strong>【技术来源】</strong> {{ currentLog.module || '-' }} / {{ currentLog.raw_title || '-' }}</p>
        <a-alert v-if="currentLog.message_truncated" message="该日志写入时过长，已安全截断" type="warning" show-icon style="margin-bottom: 12px;" />
        <div style="margin-top: 16px;">
          <div style="display: flex; justify-content: space-between; align-items: center;">
            <strong>【详细信息】</strong>
            <a-button type="link" size="small" @click="copyLogMessage">复制内容</a-button>
          </div>
          <div class="log-message-box">{{ currentLog.message }}</div>
        </div>
      </div>
    </a-modal>

    <!-- 历史系统日志 -->
    <a-modal
      v-model:visible="isLogHistoryVisible"
      title="历史系统日志"
      :footer="null"
      width="min(1200px, 94vw)"
      :destroyOnClose="true"
      :zIndex="1000"
    >
      <div class="log-history-toolbar">
        <a-select v-model:value="logHistoryScope" style="width: 130px;" @change="handleLogHistoryFilter">
          <a-select-option value="all">全部范围</a-select-option>
          <a-select-option value="global">系统日志</a-select-option>
          <a-select-option value="task">任务日志</a-select-option>
        </a-select>
        <a-select v-model:value="logHistoryLevel" allowClear placeholder="全部级别" style="width: 150px;" @change="handleLogHistoryFilter">
          <a-select-option value="info">信息</a-select-option>
          <a-select-option value="warning">警告</a-select-option>
          <a-select-option value="error">错误</a-select-option>
        </a-select>
        <a-input v-model:value="logHistoryTaskId" allowClear placeholder="任务ID" style="width: 210px;" @pressEnter="handleLogHistoryFilter" />
        <a-input v-model:value="logHistoryTitle" allowClear placeholder="标题/模块" style="width: 150px;" @pressEnter="handleLogHistoryFilter" />
        <a-input v-model:value="logHistoryMessage" allowClear placeholder="日志内容关键词" style="width: 180px;" @pressEnter="handleLogHistoryFilter" />
        <a-range-picker v-model:value="logHistoryTimeRange" show-time valueFormat="YYYY-MM-DD HH:mm:ss" :placeholder="['开始时间', '结束时间']" style="width: 360px;" @change="handleLogHistoryFilter" />
        <a-button type="primary" :loading="logHistoryLoading" @click="handleLogHistoryFilter">查 询</a-button>
        <a-button danger @click="showOnlyErrorLogs">只看异常</a-button>
        <a-button @click="resetLogHistoryFilter">重 置</a-button>
        <a-button :loading="logHistoryLoading" @click="fetchLogHistory">刷 新</a-button>
        <a-button danger @click="openLogCleanup">清理日志</a-button>
      </div>

      <a-table :columns="logHistoryColumns" :dataSource="logHistoryItems" :loading="logHistoryLoading" :pagination="false" :rowKey="record => record._id || `${record.create_time}-${record.title}-${record.message}`" :scroll="{ y: 480 }" size="middle">
        <template #bodyCell="{ column, record }">
          <template v-if="column.key === 'level'">
            <a-tag :color="getLogColor(record.level)">{{ record.level || 'unknown' }}</a-tag>
          </template>
          <template v-else-if="column.key === 'title'">
            {{ record.title || (record.level === 'error' ? '异常' : '通知') }}
          </template>
          <template v-else-if="column.key === 'message'">
            <div class="history-log-message">{{ record.message || '-' }}</div>
          </template>
          <template v-else-if="column.key === 'action'">
            <a-button type="link" size="small" @click="showLogDetail(record)">详 情</a-button>
          </template>
        </template>
      </a-table>

      <div class="log-history-pagination">
        <span>共 {{ logHistoryPagination.total }} 条日志</span>
        <a-pagination v-model:current="logHistoryPagination.current" v-model:pageSize="logHistoryPagination.pageSize" :total="logHistoryPagination.total" :pageSizeOptions="['10', '20', '50', '100']" show-size-changer show-quick-jumper @change="handleLogHistoryPageChange" />
      </div>
    </a-modal>

    <a-modal v-model:visible="isLogCleanupVisible" title="按时间段清理页面日志" :footer="null" width="620px" :zIndex="1200" :destroyOnClose="true">
      <a-alert type="warning" show-icon message="仅删除平台MongoDB中的页面/任务日志，不会删除任务、资产、扫描结果或Docker容器日志。" style="margin-bottom: 16px;" />
      <a-form layout="vertical">
        <a-form-item label="日志范围" required>
          <a-select v-model:value="logCleanupScope" :getPopupContainer="getLogCleanupPopupContainer" @change="resetLogCleanupPreview">
            <a-select-option value="all">全部页面日志</a-select-option>
            <a-select-option value="global">仅系统日志</a-select-option>
            <a-select-option value="task">仅任务日志</a-select-option>
          </a-select>
        </a-form-item>
        <a-form-item label="清理时间段" required>
          <a-range-picker v-model:value="logCleanupTimeRange" show-time valueFormat="YYYY-MM-DD HH:mm:ss" :getPopupContainer="getLogCleanupPopupContainer" :placeholder="['开始时间', '结束时间']" style="width: 100%;" @change="resetLogCleanupPreview" />
        </a-form-item>
      </a-form>
      <a-alert v-if="logCleanupCount !== null" :message="`该时间段内共有 ${logCleanupCount} 条日志`" :type="logCleanupCount > 0 ? 'info' : 'warning'" show-icon style="margin-bottom: 16px;" />
      <div style="display: flex; justify-content: flex-end; gap: 12px;">
        <a-button @click="isLogCleanupVisible = false">取 消</a-button>
        <a-button :loading="logCleanupLoading" @click="previewLogCleanup">统计待清理日志</a-button>
        <a-button danger type="primary" :loading="logCleanupLoading" :disabled="logCleanupCount === null || logCleanupCount <= 0" @click="confirmLogCleanup">确认清理</a-button>
      </div>
    </a-modal>
  </div>
</template>

<script setup>
import { ref, onMounted, onUnmounted, computed } from 'vue';
import { message, Modal } from 'ant-design-vue';
import { useRouter } from 'vue-router';
import { DatabaseOutlined, SyncOutlined, AlertOutlined, GithubOutlined, RobotOutlined, SendOutlined } from '@ant-design/icons-vue';
import * as echarts from 'echarts/core';
import { LineChart, BarChart } from 'echarts/charts';
import { TitleComponent, TooltipComponent, GridComponent, LegendComponent } from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';
import request from '@/utils/request';

echarts.use([LineChart, BarChart, TitleComponent, TooltipComponent, GridComponent, LegendComponent, CanvasRenderer]);

const router = useRouter();
const chartRef = ref(null);
let myChart = null;

// Agent 主入口：把问题带到对话工作台，由 Agent 继续执行。
const agentDraft = ref('');
const agentSamples = [
  '最近哪些任务发现了高危漏洞？',
  '列一下当前资产分组和资产数量',
  '给 example.com 下发一次资产发现任务'
];

const openAgent = () => {
  const text = agentDraft.value.trim();
  router.push(text ? { path: '/agent', query: { q: text } } : { path: '/agent' });
};

const handleHeroEnter = (event) => {
  if (event && event.shiftKey) return;
  event.preventDefault();
  openAgent();
};

// 日志弹窗相关状态
const isLogModalVisible = ref(false);
const currentLog = ref(null);
const isLogHistoryVisible = ref(false);
const logHistoryLoading = ref(false);
const logHistoryItems = ref([]);
const logHistoryScope = ref('all');
const logHistoryLevel = ref(undefined);
const logHistoryTaskId = ref('');
const logHistoryTitle = ref('');
const logHistoryMessage = ref('');
const logHistoryTimeRange = ref([]);
const logHistoryPagination = ref({ current: 1, pageSize: 20, total: 0 });
const isLogCleanupVisible = ref(false);
const logCleanupLoading = ref(false);
const logCleanupScope = ref('all');
const logCleanupTimeRange = ref([]);
const logCleanupCount = ref(null);

const logHistoryColumns = [
  { title: '时间', dataIndex: 'create_time', key: 'create_time', width: 170 },
  { title: '级别', dataIndex: 'level', key: 'level', width: 90 },
  { title: '标题', dataIndex: 'title', key: 'title', width: 150 },
  { title: '日志内容', dataIndex: 'message', key: 'message' },
  { title: '操作', key: 'action', width: 70, fixed: 'right' }
];

const showLogDetail = (log) => {
  currentLog.value = log;
  isLogModalVisible.value = true;
};

const copyLogMessage = async () => {
  const text = currentLog.value?.message || '';
  try {
    if (!navigator.clipboard) throw new Error('Clipboard API unavailable');
    await navigator.clipboard.writeText(text);
    message.success('日志内容已复制');
  } catch (error) {
    const textarea = document.createElement('textarea');
    textarea.value = text;
    textarea.style.position = 'fixed';
    textarea.style.opacity = '0';
    document.body.appendChild(textarea);
    textarea.select();
    const copied = document.execCommand('copy');
    document.body.removeChild(textarea);
    copied ? message.success('日志内容已复制') : message.error('复制失败，请手动选择文本');
  }
};

const fetchLogHistory = async () => {
  logHistoryLoading.value = true;
  try {
    const params = { page: logHistoryPagination.value.current, size: logHistoryPagination.value.pageSize, order: '-_id', scope: logHistoryScope.value };
    if (logHistoryLevel.value) params.level = logHistoryLevel.value;
    if (logHistoryTaskId.value.trim()) params.task_id = logHistoryTaskId.value.trim();
    if (logHistoryTitle.value.trim()) params.title = logHistoryTitle.value.trim();
    if (logHistoryMessage.value.trim()) params.message = logHistoryMessage.value.trim();
    if (logHistoryTimeRange.value?.length === 2) {
      params.start_time = logHistoryTimeRange.value[0];
      params.end_time = logHistoryTimeRange.value[1];
    }
    const res = await request.get('/api/syslog/', { params });
    if (res.code === 200) {
      logHistoryItems.value = res.items || [];
      logHistoryPagination.value.total = res.total || 0;
    }
  } catch (error) {
    console.error('Failed to fetch log history:', error);
    message.error('获取历史日志失败');
  } finally {
    logHistoryLoading.value = false;
  }
};

const openLogHistory = () => {
  logHistoryPagination.value.current = 1;
  isLogHistoryVisible.value = true;
  fetchLogHistory();
};

const handleLogHistoryFilter = () => {
  logHistoryPagination.value.current = 1;
  fetchLogHistory();
};

const resetLogHistoryFilter = () => {
  logHistoryScope.value = 'all';
  logHistoryLevel.value = undefined;
  logHistoryTaskId.value = '';
  logHistoryTitle.value = '';
  logHistoryMessage.value = '';
  logHistoryTimeRange.value = [];
  handleLogHistoryFilter();
};

const showOnlyErrorLogs = () => {
  logHistoryLevel.value = 'error';
  handleLogHistoryFilter();
};

const handleLogHistoryPageChange = (page, pageSize) => {
  logHistoryPagination.value.current = page;
  logHistoryPagination.value.pageSize = pageSize;
  fetchLogHistory();
};

const resetLogCleanupPreview = () => { logCleanupCount.value = null; };

const getLogCleanupPopupContainer = (triggerNode) => {
  return triggerNode?.closest?.('.ant-modal-content') || document.body;
};

const openLogCleanup = () => {
  logCleanupScope.value = logHistoryScope.value || 'all';
  logCleanupTimeRange.value = logHistoryTimeRange.value?.length === 2 ? [...logHistoryTimeRange.value] : [];
  resetLogCleanupPreview();
  isLogCleanupVisible.value = true;
};

const buildLogCleanupPayload = () => {
  if (!logCleanupTimeRange.value?.length || logCleanupTimeRange.value.length !== 2) {
    message.warning('请选择需要清理的开始时间和结束时间');
    return null;
  }
  return { scope: logCleanupScope.value, start_time: logCleanupTimeRange.value[0], end_time: logCleanupTimeRange.value[1] };
};

const previewLogCleanup = async () => {
  const payload = buildLogCleanupPayload();
  if (!payload) return;
  logCleanupLoading.value = true;
  try {
    const res = await request.post('/api/syslog/cleanup/preview', payload);
    if (res.code === 200) logCleanupCount.value = Number(res.data?.count || 0);
    else message.error(res.message || '统计待清理日志失败');
  } catch (error) {
    console.error('Failed to preview log cleanup:', error);
  } finally {
    logCleanupLoading.value = false;
  }
};

const confirmLogCleanup = () => {
  const payload = buildLogCleanupPayload();
  if (!payload || !logCleanupCount.value) return;
  Modal.confirm({
    title: '确认清理该时间段日志',
    content: `将永久删除 ${logCleanupCount.value} 条页面日志。任务、资产和扫描结果不会被删除。`,
    okText: '确认清理',
    okType: 'danger',
    cancelText: '取消',
    zIndex: 1300,
    async onOk() {
      logCleanupLoading.value = true;
      try {
        const res = await request.post('/api/syslog/cleanup', payload);
        if (res.code !== 200) throw new Error(res.message || '日志清理失败');
        const deleted = Number(res.data?.deleted_count || 0);
        message.success(`已清理 ${deleted} 条日志`);
        isLogCleanupVisible.value = false;
        logCleanupCount.value = null;
        logHistoryPagination.value.current = 1;
        await Promise.all([fetchLogHistory(), fetchLogs()]);
      } catch (error) {
        message.error(error.message || '日志清理失败');
        throw error;
      } finally {
        logCleanupLoading.value = false;
      }
    }
  });
};

// 数据
const stats = ref({
  total_assets: 0, today_tasks: 0, today_new_assets: 0,
  vuln: { xingxun_total: 0, nuclei_critical: 0, nuclei_high: 0, nuclei_medium: 0, nuclei_low: 0, agent_total: 0, agent_critical: 0, agent_high: 0 },
  github_monitors: 0
});

const sysInfo = ref({ cpu_percent: 0, mem_percent: 0, disk_percent: 0, tasks: { running: 0, waiting: 0 } });
const logs = ref([]);

const getLogColor = (level) => ({ info: 'blue', success: 'green', warning: 'orange', error: 'red' }[level] || 'gray');

// 动态颜色
const cpuColor = computed(() => sysInfo.value.cpu_percent > 80 ? '#ef4444' : '#14b8a6');
const memColor = computed(() => sysInfo.value.mem_percent > 80 ? '#ef4444' : '#3b82f6');
const diskColor = computed(() => sysInfo.value.disk_percent > 90 ? '#ef4444' : '#22c55e');

const fetchStats = async () => {
  try {
    const res = await request.get('/api/dashboard/stats');
    if (res.code === 200) stats.value = res.data;
  } catch (error) { console.error('Failed to fetch stats:', error); }
};

const fetchSysInfo = async () => {
  try {
    const res = await request.get('/api/dashboard/sysinfo');
    if (res.code === 200) sysInfo.value = res.data;
  } catch (error) { console.error('Failed to fetch sysinfo:', error); }
};

const fetchLogs = async () => {
  try {
    const res = await request.get('/api/dashboard/logs');
    if (res.code === 200) logs.value = res.data.logs;
  } catch (error) { console.error('Failed to fetch logs:', error); }
};

const fetchTrendAndRender = async () => {
  try {
    const res = await request.get('/api/dashboard/trend');
    if (res.code === 200 && myChart) {
      const { days, assets, vulns } = res.data;
      const option = {
        tooltip: {
          trigger: 'axis',
          axisPointer: { type: 'cross', crossStyle: { color: '#cbd5e1' } },
          backgroundColor: 'rgba(255,255,255,0.96)',
          borderColor: '#e2e8f0',
          textStyle: { color: '#334155', fontSize: 12 },
          padding: [10, 14],
          shadowColor: 'rgba(0,0,0,0.08)',
          shadowBlur: 12,
          shadowOffsetY: 4,
        },
        legend: { show: false },
        grid: { left: '3%', right: '4%', bottom: '3%', top: '18%', containLabel: true },
        xAxis: [{
          type: 'category', data: days, axisPointer: { type: 'shadow' },
          axisLine: { lineStyle: { color: '#e2e8f0' } },
          axisLabel: { color: '#64748b', fontSize: 11 },
          axisTick: { show: false },
        }],
        yAxis: [
          {
            type: 'value', name: '站点数', nameTextStyle: { color: '#94a3b8', fontSize: 11, padding: [0, 0, 0, 24] },
            axisLabel: { color: '#94a3b8', fontSize: 11 },
            splitLine: { lineStyle: { type: 'dashed', color: '#f1f5f9' } },
            axisLine: { show: false },
            axisTick: { show: false },
          },
          {
            type: 'value', name: '漏洞数', nameTextStyle: { color: '#94a3b8', fontSize: 11, padding: [0, 24, 0, 0] },
            axisLabel: { color: '#94a3b8', fontSize: 11 },
            splitLine: { show: false },
            axisLine: { show: false },
            axisTick: { show: false },
          }
        ],
        series: [
          {
            name: '新增站点', type: 'line', smooth: true, symbolSize: 6, data: assets,
            itemStyle: { color: '#3b82f6' },
            lineStyle: { width: 2.5, color: '#3b82f6' },
            areaStyle: { color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [{ offset: 0, color: 'rgba(59,130,246,0.18)' }, { offset: 1, color: 'rgba(59,130,246,0.02)' }]) },
          },
          {
            name: '漏洞', type: 'bar', yAxisIndex: 1, barMaxWidth: 18,
            itemStyle: { color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [{ offset: 0, color: '#f87171' }, { offset: 1, color: '#ef4444' }]), borderRadius: [4, 4, 0, 0] },
            data: vulns,
          }
        ]
      };
      myChart.setOption(option);
    }
  } catch (error) { console.error('Failed to fetch trend:', error); }
};

let sysInfoTimer = null;
let chartObserver = null;

onMounted(() => {
  if (chartRef.value) {
    myChart = echarts.init(chartRef.value);
    chartObserver = new ResizeObserver(() => myChart?.resize());
    chartObserver.observe(chartRef.value);
  }
  Promise.all([fetchStats(), fetchLogs(), fetchTrendAndRender(), fetchSysInfo()]);
  sysInfoTimer = setInterval(() => { fetchSysInfo(); }, 5000);
});

onUnmounted(() => {
  if (sysInfoTimer) clearInterval(sysInfoTimer);
  chartObserver?.disconnect();
  if (myChart) myChart.dispose();
});
</script>

<style scoped>
.dashboard-page {
  padding: 0;
  background: transparent;
}

/* ========== 页面顶部 ========== */
.page-header {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 20px;
  margin-bottom: 24px;
  padding: 0 4px;
}
.page-header-left { display: flex; flex-direction: column; gap: 4px; }
.page-header-eyebrow {
  font-size: 11px;
  font-weight: 700;
  letter-spacing: .12em;
  text-transform: uppercase;
  color: var(--xx-primary);
  opacity: .8;
}
.page-header-title {
  font-size: 28px;
  font-weight: 800;
  letter-spacing: -0.03em;
  margin: 4px 0 2px;
  color: var(--xx-text);
  line-height: 1.1;
}
.page-header-desc {
  margin: 0;
  color: var(--xx-text-muted);
  font-size: 13px;
}

/* ========== Agent 主入口 ========== */
.agent-hero {
  position: relative;
  overflow: hidden;
  margin-bottom: 16px;
  padding: 28px 30px;
  border-radius: 18px;
  background:
    radial-gradient(1200px 400px at 100% -30%, rgba(20, 184, 166, .35), transparent 60%),
    linear-gradient(135deg, #0f172a 0%, #134e4a 100%);
  box-shadow: 0 12px 40px rgba(15, 23, 42, .28);
}
.agent-hero::after {
  content: '';
  position: absolute;
  inset: 0;
  background-image: linear-gradient(rgba(255,255,255,.04) 1px, transparent 1px),
    linear-gradient(90deg, rgba(255,255,255,.04) 1px, transparent 1px);
  background-size: 36px 36px;
  pointer-events: none;
}
.hero-body { position: relative; z-index: 1; max-width: 880px; }
.hero-badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 12px;
  border: 1px solid rgba(94, 234, 212, .35);
  border-radius: 999px;
  background: rgba(20, 184, 166, .16);
  color: #5eead4;
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: .04em;
}
.hero-title {
  margin: 14px 0 6px;
  color: #f8fafc;
  font-size: 26px;
  font-weight: 800;
  letter-spacing: -0.02em;
  line-height: 1.2;
}
.hero-desc {
  margin: 0 0 18px;
  color: #94a3b8;
  font-size: 13px;
  line-height: 1.7;
}
.hero-input { display: flex; gap: 10px; align-items: flex-end; }
.hero-input :deep(textarea) {
  resize: none;
  background: rgba(255, 255, 255, .96) !important;
  border-radius: 10px !important;
  border: 1px solid rgba(148, 163, 184, .3) !important;
  box-shadow: none !important;
  font-size: 13.5px;
}
.hero-send {
  height: 40px !important;
  padding: 0 20px !important;
  border: none !important;
  border-radius: 10px !important;
  background: linear-gradient(135deg, #14b8a6, #0f766e) !important;
  box-shadow: 0 4px 16px rgba(20, 184, 166, .4) !important;
  font-weight: 600;
  display: inline-flex !important;
  align-items: center;
  gap: 6px;
}
.hero-samples { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 14px; }
.hero-chip {
  margin: 0;
  cursor: pointer;
  border: 1px solid rgba(148, 163, 184, .35);
  border-radius: 999px;
  background: rgba(15, 23, 42, .35);
  color: #cbd5e1;
  font-size: 11.5px;
}
.hero-chip:hover { border-color: #5eead4; color: #5eead4; }

/* ========== 指标卡片行 ========== */
.metrics-row {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 16px;
  margin-bottom: 16px;
}
.metric-card {
  background: #fff;
  border: 1px solid var(--xx-border);
  border-radius: 16px;
  padding: 22px 24px;
  display: flex;
  align-items: center;
  gap: 18px;
  cursor: default;
  transition: all .25s cubic-bezier(.4,0,.2,1);
  position: relative;
  overflow: hidden;
  box-shadow: 0 1px 3px rgba(16,28,50,0.04);
}
.metric-card::before {
  content: '';
  position: absolute;
  top: 0; left: 0; right: 0;
  height: 3px;
  border-radius: 16px 16px 0 0;
  opacity: 0;
  transition: opacity .25s ease;
}
.metric-card:hover {
  transform: translateY(-3px);
  box-shadow: 0 8px 30px rgba(16,28,50,0.10);
  border-color: transparent;
}
.metric-card:hover::before { opacity: 1; }

.metric-blue::before { background: linear-gradient(90deg, #3b82f6, #60a5fa); }
.metric-green::before { background: linear-gradient(90deg, #0f766e, #14b8a6); }
.metric-red::before  { background: linear-gradient(90deg, #dc2626, #f87171); }
.metric-dark::before { background: linear-gradient(90deg, #1e293b, #475569); }

.metric-icon-wrap {
  width: 52px;
  height: 52px;
  border-radius: 14px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 24px;
  flex-shrink: 0;
  background: linear-gradient(135deg, rgba(59,130,246,.12), rgba(59,130,246,.04));
  color: #3b82f6;
}
.metric-icon-green { background: linear-gradient(135deg, rgba(15,118,110,.12), rgba(20,184,166,.04)); color: #0f766e; }
.metric-icon-red  { background: linear-gradient(135deg, rgba(239,68,68,.12), rgba(248,113,113,.04)); color: #ef4444; }
.metric-icon-dark { background: linear-gradient(135deg, rgba(30,41,59,.10), rgba(71,85,105,.04)); color: #334155; }

.metric-body { flex: 1; min-width: 0; }
.metric-value {
  font-size: 34px;
  font-weight: 800;
  letter-spacing: -0.03em;
  line-height: 1;
  color: var(--xx-text);
  margin-bottom: 6px;
}
.metric-value-green { color: #0f766e; }
.metric-value-red   { color: #ef4444; }
.metric-value-dark  { color: #1e293b; }
.metric-label {
  font-size: 12px;
  color: var(--xx-text-muted);
  font-weight: 500;
  letter-spacing: 0.02em;
}
.metric-sub {
  font-size: 12px;
  color: var(--xx-text-muted);
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
  line-height: 1.5;
}
.metric-sub em { font-style: normal; color: var(--xx-text); font-weight: 700; }
.vuln-divider { color: #cbd5e1; margin: 0 2px; }
.vuln-crit  { color: #dc2626; cursor: pointer; font-weight: 600; }
.vuln-high  { color: #ef4444; cursor: pointer; font-weight: 600; }
.vuln-med   { color: #f59e0b; cursor: pointer; font-weight: 600; }
.vuln-low   { color: #3b82f6; cursor: pointer; font-weight: 600; }
.vuln-agent { color: #7c3aed; cursor: pointer; font-weight: 600; }
.vuln-crit:hover, .vuln-high:hover, .vuln-med:hover, .vuln-low:hover, .vuln-agent:hover { text-decoration: underline; }

.metric-badge {
  position: absolute;
  top: 12px;
  right: 12px;
  font-size: 10px;
  color: var(--xx-text-muted);
  background: #f1f5f9;
  border-radius: 20px;
  padding: 2px 8px;
  font-weight: 500;
  opacity: 0;
  transition: opacity .2s ease;
}
.metric-card:hover .metric-badge { opacity: 1; }
.metric-badge-dark { background: #e2e8f0; }
.metric-card.clickable { cursor: pointer; }

/* ========== 系统状态行 ========== */
.sys-row {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
  margin-bottom: 16px;
}
.sys-card {
  background: #fff;
  border: 1px solid var(--xx-border);
  border-radius: 16px;
  padding: 20px 24px;
  box-shadow: 0 1px 3px rgba(16,28,50,0.04);
}
.sys-card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 20px;
}
.sys-card-title {
  font-size: 13px;
  font-weight: 650;
  color: var(--xx-text);
  letter-spacing: 0.01em;
}
.sys-card-live {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  color: var(--xx-text-muted);
}
.live-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #22c55e;
  animation: pulse 2s infinite;
}
@keyframes pulse {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: .5; transform: scale(1.2); }
}

.sys-gauges {
  display: flex;
  align-items: center;
  justify-content: space-around;
  gap: 12px;
}
.gauge-item {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
}
.gauge-label {
  font-size: 12px;
  font-weight: 600;
  color: var(--xx-text-muted);
  letter-spacing: .04em;
  text-transform: uppercase;
  margin-top: 4px;
}

/* Celery */
.celery-stats {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 0;
  height: 80px;
}
.celery-stat {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  flex: 1;
}
.celery-stat-num {
  font-size: 36px;
  font-weight: 800;
  letter-spacing: -0.03em;
  line-height: 1;
}
.celery-stat.running .celery-stat-num { color: #0f766e; }
.celery-stat.waiting .celery-stat-num { color: #f59e0b; }
.celery-stat.info .celery-stat-num   { color: #64748b; }
.celery-stat-label {
  font-size: 11px;
  color: var(--xx-text-muted);
  font-weight: 500;
  text-transform: uppercase;
  letter-spacing: .06em;
}
.celery-stat-divider {
  width: 1px;
  height: 48px;
  background: var(--xx-border);
  flex-shrink: 0;
}
.celery-tag { font-size: 11px; border-radius: 20px; }

/* ========== 图表 + 日志行 ========== */
.chart-log-row {
  display: grid;
  grid-template-columns: 2fr 1fr;
  gap: 16px;
  align-items: start;
}
.chart-panel, .log-panel {
  background: #fff;
  border: 1px solid var(--xx-border);
  border-radius: 16px;
  box-shadow: 0 1px 3px rgba(16,28,50,0.04);
  overflow: hidden;
}
.panel-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 18px 22px 14px;
  border-bottom: 1px solid var(--xx-border);
}
.panel-title {
  font-size: 13px;
  font-weight: 650;
  color: var(--xx-text);
  letter-spacing: 0.01em;
}
.panel-action-btn { font-size: 12px; padding: 0; }
.panel-legend { display: flex; gap: 14px; }
.legend-item { display: flex; align-items: center; gap: 5px; font-size: 11px; color: var(--xx-text-muted); }
.legend-dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }
.legend-dot-line { background: #3b82f6; }
.legend-dot-bar  { background: #ef4444; }

.chart-container { width: 100%; height: 300px; }

/* 日志列表 */
.log-list {
  padding: 8px 0;
  max-height: 352px;
  overflow-y: auto;
}
.log-item {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 12px 18px;
  cursor: pointer;
  transition: background .15s ease;
  border-bottom: 1px solid #f8fafc;
}
.log-item:last-child { border-bottom: none; }
.log-item:hover { background: #f8fafc; }
.log-time {
  font-size: 11px;
  color: #94a3b8;
  white-space: nowrap;
  padding-top: 2px;
  font-variant-numeric: tabular-nums;
}
.log-tag { flex-shrink: 0; font-size: 10px; }
.log-title {
  font-size: 12px;
  font-weight: 600;
  color: var(--xx-text);
  flex-shrink: 0;
  min-width: 60px;
}
.log-msg {
  font-size: 12px;
  color: var(--xx-text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  flex: 1;
}
.log-empty { padding: 40px 0; }

.log-message-box {
  margin-top: 8px;
  padding: 12px;
  background-color: #f8fafc;
  border: 1px solid #e5eaf1;
  border-radius: 8px;
  font-family: monospace;
  white-space: pre-wrap;
  word-wrap: break-word;
  color: #333;
  max-height: 300px;
  overflow-y: auto;
}
.log-history-toolbar {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: center;
  margin-bottom: 16px;
}
.history-log-message {
  max-width: 430px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.log-history-pagination {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-top: 16px;
  color: rgba(0, 0, 0, 0.65);
}

/* ========== 响应式 ========== */
@media (max-width: 1400px) {
  .metrics-row { grid-template-columns: repeat(2, 1fr); }
}
@media (max-width: 1100px) {
  .sys-row { grid-template-columns: 1fr; }
  .chart-log-row { grid-template-columns: 1fr; }
  .chart-container { height: 260px; }
}
@media (max-width: 760px) {
  .metrics-row { grid-template-columns: 1fr; }
  .page-header { flex-direction: column; align-items: flex-start; }
  .page-header-title { font-size: 22px; }
  .metric-value { font-size: 28px; }
  .agent-hero { padding: 20px 18px; }
  .hero-title { font-size: 20px; }
  .hero-input { flex-direction: column; align-items: stretch; }
  .hero-send { width: 100%; justify-content: center; }
}
@media (prefers-reduced-motion: reduce) {
  .metric-card, .hero-send, .live-dot { transition: none; animation: none; }
  .metric-card:hover { transform: none; }
}
</style>
