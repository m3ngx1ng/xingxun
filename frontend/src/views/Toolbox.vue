<template>
  <div class="toolbox-page">
    <header class="toolbox-heading">
      <div>
        <h1>工具库</h1>
        <p>平台依赖的扫描工具不再随镜像下发，首次使用前请在此完成下载安装；也可添加自己的工具。</p>
      </div>
      <a-button type="primary" @click="openAddModal">
        <template #icon><PlusOutlined /></template>添加工具
      </a-button>
    </header>

    <a-alert
      v-if="missingRequired.length"
      type="warning"
      show-icon
      class="toolbox-alert"
      message="平台依赖工具未就绪"
      :description="'未安装：' + missingRequired.join('、') + '。未安装时相关任务会被直接拦截，请先点击下方“下载安装”。'"
    />
    <a-alert v-if="loadError" type="error" show-icon :message="loadError" class="toolbox-alert">
      <template #action><a-button size="small" @click="load()">重新加载</a-button></template>
    </a-alert>

    <a-spin :spinning="loading && !items.length">
      <a-empty v-if="!loading && !items.length" description="暂无工具条目" />
      <a-row v-else :gutter="[16, 16]">
        <a-col v-for="item in items" :key="item.name" :xs="24" :lg="12" :xxl="8">
          <a-card size="small" class="tool-card">
            <div class="tool-head">
              <div class="tool-title">
                <span class="tool-name">{{ item.display_name }}</span>
                <a-tag :color="statusColor(item)">{{ statusText(item) }}</a-tag>
                <a-tag v-if="item.builtin === false">自定义</a-tag>
              </div>
              <span class="tool-version">{{ item.version }}</span>
            </div>

            <p class="tool-summary">{{ item.summary }}</p>

            <div class="tool-meta">
              <span v-if="(item.needed_by || []).length">使用场景：{{ item.needed_by.join(' / ') }}</span>
              <span v-if="item.bin_path" class="tool-path">安装路径：{{ item.bin_path }}</span>
              <span v-if="item.proxy_args" class="tool-path">代理参数：{{ item.proxy_args }}</span>
            </div>

            <a-alert
              v-if="item.status === 'error'"
              type="error"
              show-icon
              class="tool-error"
              :message="item.error || '安装失败'"
            />
            <p v-else-if="item.status === 'installing' && item.last_log" class="tool-progress">{{ item.last_log }}</p>

            <div class="tool-actions">
              <a-button
                v-if="item.install_mode === 'local'"
                size="small"
                disabled
              >随源码内置</a-button>
              <template v-else>
                <a-button
                  type="primary"
                  size="small"
                  :loading="item.status === 'installing'"
                  @click="install(item)"
                >{{ item.installed ? '重新安装' : '下载安装' }}</a-button>
                <a-upload
                  :show-upload-list="false"
                  :accept="'.zip,.tar.gz,.tgz,.tar.bz2,.tar.xz'"
                  :before-upload="() => item.status !== 'installing'"
                  :custom-request="(options) => uploadPackage(item, options)"
                >
                  <a-button size="small" :disabled="item.status === 'installing'">上传工具包</a-button>
                </a-upload>
              </template>
              <a-button size="small" @click="showLog(item)">安装日志</a-button>
              <a-button size="small" @click="openProxyModal(item)">代理设置</a-button>
              <a-button
                v-if="item.install_mode !== 'local' && item.builtin !== false"
                size="small"
                type="link"
                @click="openUrlModal(item)"
              >自定义地址</a-button>
              <a-button
                v-if="item.builtin === false"
                size="small"
                danger
                @click="removeCustom(item)"
              >删除</a-button>
              <a-popconfirm
                v-else-if="item.installed && item.install_mode !== 'local'"
                title="确认卸载该工具？卸载后相关扫描会被拦截"
                ok-text="卸载"
                cancel-text="取消"
                @confirm="uninstall(item)"
              >
                <a-button size="small" danger>卸载</a-button>
              </a-popconfirm>
            </div>
          </a-card>
        </a-col>
      </a-row>
    </a-spin>

    <a-modal v-model:visible="addVisible" title="添加自定义工具" @ok="submitCustom" :confirm-loading="adding" ok-text="添加" cancel-text="取消">
      <a-form layout="vertical" class="add-form">
        <a-form-item label="工具标识" required extra="用于安装目录名，只能用小写字母、数字、点、下划线、连字符">
          <a-input v-model:value="addForm.name" placeholder="例如 fscan" />
        </a-form-item>
        <a-form-item label="显示名称">
          <a-input v-model:value="addForm.display_name" placeholder="例如 Fscan 内网扫描" />
        </a-form-item>
        <a-form-item label="版本">
          <a-input v-model:value="addForm.version" placeholder="默认 custom" />
        </a-form-item>
        <a-form-item label="下载地址" extra="https 链接，域名需在平台白名单内；留空则稍后上传工具包">
          <a-input v-model:value="addForm.source_url" placeholder="https://github.com/.../tool_linux_amd64.tar.gz" />
        </a-form-item>
        <a-form-item label="可执行文件相对路径" extra="压缩包解压后相对路径，例如 fscan 或 bin/tool；纯资源包可留空">
          <a-input v-model:value="addForm.bin_relpath" placeholder="fscan" />
        </a-form-item>
        <a-form-item label="说明">
          <a-textarea v-model:value="addForm.summary" :rows="2" placeholder="用途简介，便于团队识别" />
        </a-form-item>
        <a-form-item label="代理参数（可选）" extra="执行时自动拼到命令里，例如 --proxy=http://proxy.example.com:8080">
          <a-input v-model:value="addForm.proxy_args" placeholder="--proxy=http://proxy.example.com:8080" allow-clear />
        </a-form-item>
      </a-form>
    </a-modal>

    <a-modal
      v-model:visible="proxyVisible"
      :title="'代理设置 · ' + proxyTitle"
      ok-text="保存"
      cancel-text="取消"
      :confirm-loading="proxySaving"
      @ok="saveProxy"
    >
      <p class="url-tip">填写该工具的代理参数，执行时自动拼到命令里；留空表示不使用代理。</p>
      <a-input v-model:value="proxyValue" :placeholder="proxyPlaceholder" allow-clear />
      <p class="url-tip">示例：nmap 用 <code>--proxy=http://proxy.example.com:8080</code>；部分工具用 <code>--proxy http://proxy.example.com:8080</code>，按工具文档填写。</p>
    </a-modal>

    <a-modal v-model:visible="logVisible" :title="'安装日志 · ' + logTitle" :footer="null" width="760px">
      <pre class="tool-log">{{ logText || '暂无日志' }}</pre>
    </a-modal>

    <a-modal
      v-model:visible="urlVisible"
      title="自定义下载地址"
      ok-text="开始安装"
      cancel-text="取消"
      :confirm-loading="urlSubmitting"
      @ok="installWithUrl"
    >
      <p class="url-tip">默认地址不可用时可改填镜像地址；仅支持 https，且域名需在平台白名单内。</p>
      <a-input v-model:value="customUrl" :placeholder="urlPlaceholder" allow-clear />
    </a-modal>
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue';
import { message } from 'ant-design-vue';
import { PlusOutlined } from '@ant-design/icons-vue';
import request from '@/utils/request';

const items = ref([]);
const summary = ref({ missing_required: [] });
const loading = ref(false);
const loadError = ref('');

const logVisible = ref(false);
const logText = ref('');
const logTitle = ref('');

const urlVisible = ref(false);
const customUrl = ref('');
const urlPlaceholder = ref('');
const urlTool = ref(null);
const urlSubmitting = ref(false);

const proxyVisible = ref(false);
const proxyValue = ref('');
const proxyPlaceholder = ref('--proxy=http://proxy.example.com:8080');
const proxyTool = ref(null);
const proxySaving = ref(false);

const addVisible = ref(false);
const adding = ref(false);
const addForm = reactive({
  name: '',
  display_name: '',
  version: '',
  source_url: '',
  bin_relpath: '',
  summary: '',
  proxy_args: '',
});

let pollTimer = null;

const missingRequired = computed(() => summary.value.missing_required || []);

const statusText = (item) => {
  if (item.status === 'installing') return '安装中';
  if (item.installed) return '已安装';
  if (item.status === 'error') return '安装失败';
  return '未安装';
};

const statusColor = (item) => {
  if (item.status === 'installing') return 'processing';
  if (item.installed) return 'success';
  if (item.status === 'error') return 'error';
  return 'default';
};

const schedulePoll = () => {
  if (pollTimer) {
    clearTimeout(pollTimer);
    pollTimer = null;
  }
  if (!items.value.some((item) => item.status === 'installing')) return;
  pollTimer = setTimeout(() => load(true), 3000);
};

const load = async (silent = false) => {
  if (!silent) loading.value = true;
  try {
    const res = await request.get('/toolbox/');
    if (res.code !== 200) {
      loadError.value = res.message || '工具库状态读取失败';
      return;
    }
    loadError.value = '';
    items.value = res.data.items || [];
    summary.value = res.data.summary || { missing_required: [] };
    schedulePoll();
  } catch (error) {
    loadError.value = '工具库状态读取失败，请检查后端服务';
  } finally {
    loading.value = false;
  }
};

const install = async (item, sourceUrl = '') => {
  const res = await request.post(`/toolbox/${item.name}/install`, { source_url: sourceUrl });
  if (res.code === 200) {
    message.success('已开始安装，完成后自动刷新状态');
    await load(true);
  } else {
    message.error(res.message || '安装启动失败');
  }
};

const installWithUrl = async () => {
  if (!urlTool.value) return;
  urlSubmitting.value = true;
  try {
    await install(urlTool.value, customUrl.value.trim());
    urlVisible.value = false;
  } finally {
    urlSubmitting.value = false;
  }
};

const uploadPackage = async (item, options) => {
  const form = new FormData();
  form.append('file', options.file);
  try {
    const res = await request.post(`/toolbox/${item.name}/upload`, form, { timeout: 600000 });
    if (res.code === 200) {
      message.success('工具包已上传，正在安装');
      options.onSuccess?.(res, options.file);
      await load(true);
    } else {
      message.error(res.message || '上传失败');
      options.onError?.(new Error(res.message || '上传失败'));
    }
  } catch (error) {
    message.error('上传失败，请检查文件大小与网络');
    options.onError?.(error);
  }
};

const openUrlModal = (item) => {
  urlTool.value = item;
  customUrl.value = item.source_url || '';
  urlPlaceholder.value = item.default_url || 'https://example.com/tool.tar.gz';
  urlVisible.value = true;
};

const openAddModal = () => {
  Object.assign(addForm, {
    name: '',
    display_name: '',
    version: '',
    source_url: '',
    bin_relpath: '',
    summary: '',
    proxy_args: '',
  });
  addVisible.value = true;
};

const submitCustom = async () => {
  if (!/^[a-z0-9][a-z0-9._-]{1,40}$/.test(addForm.name.trim())) {
    message.error('工具标识只能使用小写字母、数字、点、下划线、连字符，长度 2-41');
    return;
  }
  adding.value = true;
  try {
    const res = await request.post('/toolbox/custom', {
      name: addForm.name.trim(),
      display_name: addForm.display_name.trim(),
      version: addForm.version.trim(),
      source_url: addForm.source_url.trim(),
      bin_relpath: addForm.bin_relpath.trim(),
      summary: addForm.summary.trim(),
      proxy_args: addForm.proxy_args.trim(),
    });
    if (res.code === 200) {
      message.success('已添加，请点击“下载安装”或上传工具包');
      addVisible.value = false;
      await load(true);
    } else {
      message.error(res.message || '添加失败');
    }
  } finally {
    adding.value = false;
  }
};

const removeCustom = async (item) => {
  const res = await request.delete(`/toolbox/${item.name}`);
  if (res.code === 200) {
    message.success('已删除');
    await load(true);
  } else {
    message.error(res.message || '删除失败');
  }
};

const uninstall = async (item) => {
  const res = await request.delete(`/toolbox/${item.name}`);
  if (res.code === 200) {
    message.success('已卸载');
    await load(true);
  } else {
    message.error(res.message || '卸载失败');
  }
};

const openProxyModal = (item) => {
  proxyTool.value = item;
  proxyValue.value = item.proxy_args || '';
  proxyPlaceholder.value = '--proxy=http://proxy.example.com:8080';
  proxyVisible.value = true;
};

const saveProxy = async () => {
  if (!proxyTool.value) return;
  proxySaving.value = true;
  try {
    const res = await request.post(`/toolbox/${proxyTool.value.name}/proxy`, {
      proxy_args: proxyValue.value.trim(),
    });
    if (res.code === 200) {
      message.success(proxyValue.value.trim() ? '代理参数已保存' : '已清除代理参数');
      proxyVisible.value = false;
      await load(true);
    } else {
      message.error(res.message || '代理设置保存失败');
    }
  } finally {
    proxySaving.value = false;
  }
};

const showLog = async (item) => {
  logTitle.value = item.display_name;
  logText.value = '加载中…';
  logVisible.value = true;
  try {
    const res = await request.get(`/toolbox/${item.name}`);
    if (res.code === 200) {
      logText.value = (res.data.log || []).join('\n');
    } else {
      logText.value = res.message || '日志读取失败';
    }
  } catch (error) {
    logText.value = '日志读取失败';
  }
};

onMounted(() => load());
onUnmounted(() => {
  if (pollTimer) clearTimeout(pollTimer);
});
</script>

<style scoped>
.toolbox-page { padding: 20px 22px 28px; }
.toolbox-heading { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; }
.toolbox-heading h1 { margin: 0 0 6px; font-size: 18px; font-weight: 700; color: var(--xx-text); }
.toolbox-heading p { margin: 0 0 16px; color: var(--xx-text-muted); font-size: 13px; }
.toolbox-alert { margin-bottom: 14px; }

.tool-card { height: 100%; border-radius: 10px; }
.tool-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.tool-title { display: flex; align-items: center; gap: 8px; min-width: 0; flex-wrap: wrap; }
.tool-name { font-weight: 650; font-size: 14px; color: var(--xx-text); }
.tool-version { color: var(--xx-text-muted); font-size: 12px; font-weight: 600; }
.tool-summary { margin: 10px 0; color: #475569; font-size: 13px; line-height: 1.6; }

.tool-meta { display: flex; flex-direction: column; gap: 4px; color: var(--xx-text-muted); font-size: 12px; }
.tool-path { word-break: break-all; }
.tool-error { margin-top: 10px; }
.tool-progress { margin: 10px 0 0; color: var(--xx-text-muted); font-size: 12px; word-break: break-all; }

.tool-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-top: 14px; }

.tool-log {
  margin: 0;
  max-height: 460px;
  overflow: auto;
  padding: 12px;
  background: #0f172a;
  color: #cbd5e1;
  border-radius: 8px;
  font-size: 12px;
  line-height: 1.7;
  white-space: pre-wrap;
  word-break: break-all;
}

.url-tip { color: var(--xx-text-muted); font-size: 12px; }
.add-form { max-height: 60vh; overflow-y: auto; padding-right: 4px; }

@media (max-width: 760px) {
  .toolbox-page { padding: 14px 12px 20px; }
  .toolbox-heading { flex-direction: column; align-items: stretch; }
}
</style>
