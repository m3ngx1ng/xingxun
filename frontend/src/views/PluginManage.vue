<template>
  <div class="plugin-page">
    <header class="plugin-heading">
      <h1>插件管理</h1><p>管理域名收集扩展能力与 AI 客户端连接。</p>
    </header>
    <a-alert v-if="loadError" type="error" show-icon :message="loadError" class="load-error">
      <template #action><a-button size="small" @click="loadConfig">重新加载</a-button></template>
    </a-alert>
    <a-spin :spinning="loading">
      <fieldset :disabled="!loaded || loading || saving" class="plugin-fields">
        <a-tabs v-model:activeKey="activeTab">
          <a-tab-pane key="domain" tab="域名收集扩展插件">
            <p class="plugin-description">管理各来源的启用状态和查询参数。</p>
            <a-form layout="vertical">
              <a-card title="域名收集扩展插件" size="small" style="border-radius: 6px;">
                <div style="background: #fafafa; border-radius: 4px; padding: 12px;">
                  <a-row :gutter="[12, 12]">
                    <a-col :xs="24" :md="12" :xl="8" v-for="(conf, pluginName) in domainConfig" :key="pluginName">
                      <div style="border: 1px solid #e8e8e8; background: #fff; padding: 12px; border-radius: 4px; min-height: 110px; position: relative;">
                        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px;">
                          <span style="font-weight: 600; text-transform: uppercase; color: var(--xx-primary);">{{ pluginName }}</span>
                          <a-switch v-model:checked="conf.enable" size="small" />
                        </div>
              
                        <a-input-password
                          v-if="conf.hasOwnProperty('api_key')"
                          v-model:value="conf.api_key"
                          placeholder="API Key"
                          size="small"
                        />
                        <div v-if="pluginName === 'hunter_qax'" style="margin-top: 8px; display: flex; gap: 8px;">
                          <a-input-number v-model:value="conf.max_page" placeholder="Max Page" size="small" style="flex: 1;" />
                          <a-input-number v-model:value="conf.page_size" placeholder="Page Size" size="small" style="flex: 1;" />
                        </div>
                        <div v-if="pluginName === 'certspotter'" style="margin-top: 8px;">
                          <a-input-number v-model:value="conf.max_page" placeholder="Max Page" size="small" style="width: 100%;" />
                        </div>
                        <div v-if="pluginName === 'shodan'" style="margin-top: 8px; display: flex; gap: 8px;">
                          <a-tooltip title="免费InternetDB步骤最多查询的公网IPv4数量，建议保持3。">
                            <a-input-number v-model:value="conf.max_ips" :min="1" :max="10" placeholder="Max IPs" size="small" style="flex: 1;" />
                          </a-tooltip>
                          <a-tooltip title="配置API Key后，官方Shodan搜索最多查询的页数；未配置Key时自动跳过。">
                            <a-input-number v-model:value="conf.max_page" :min="1" :max="5" placeholder="Max Page" size="small" style="flex: 1;" />
                          </a-tooltip>
                        </div>
                        <div v-if="pluginName === 'shodan'" style="margin-top: 8px; color: #999; font-size: 12px; line-height: 1.5;">
                          启用后先查询免费InternetDB；未配置或无法使用API Key时记录日志并继续后续流程。
                        </div>
                        <a-input-password
                          v-if="conf.hasOwnProperty('quake_token')"
                          v-model:value="conf.quake_token"
                          placeholder="Quake Token"
                          size="small"
                          style="margin-top: 8px;"
                        />
                        <div v-if="pluginName === 'passivetotal'" style="margin-top: 8px; display: flex; flex-direction: column; gap: 8px;">
                          <a-input v-model:value="conf.auth_email" placeholder="Auth Email" size="small" />
                          <a-input-password v-model:value="conf.auth_key" placeholder="Auth Key" size="small" />
                        </div>
                      </div>
                    </a-col>
                  </a-row>
                </div>
              </a-card>
            </a-form>
            <div class="save-bar"><a-button type="primary" :disabled="!loaded || loading" :loading="saving" @click="saveConfig('query_plugin_config')">保存域名插件配置</a-button></div>
          </a-tab-pane>
          <a-tab-pane key="mcp" tab="MCP 插件">
            <a-form layout="vertical">
              <a-card title="MCP 插件 · AI 工具连接" size="small" style="margin-bottom: 16px; border-radius: 6px;">
                <a-alert type="info" show-icon message="允许 AI 查询任务、资产组及完整结果：证书、服务、漏洞证据、WIH、企业资产、ICP、截图与已保存的 HTTP 内容。"
                  description="修改后点击页面底部保存。独立令牌可读取上述数据；关闭插件或更换令牌后，客户端的下一次请求立即受控。" style="margin-bottom: 16px;" />
                <a-row :gutter="24">
                  <a-col :xs="24" :md="8">
                    <a-form-item label="启用 MCP 插件"><a-switch v-model:checked="mcpConfig.enable" /></a-form-item>
                  </a-col>
                  <a-col :xs="24" :md="8">
                    <a-form-item label="客户端连接方式">
                      <a-select v-model:value="mcpConfig.transport">
                        <a-select-option value="stdio">stdio（本地 Python 桥接）</a-select-option>
                        <a-select-option value="streamable_http">Streamable HTTP（远程连接）</a-select-option>
                      </a-select>
                    </a-form-item>
                  </a-col>
                  <a-col :xs="24" :md="8">
                    <a-form-item label="桥接请求超时（秒）"><a-input-number v-model:value="mcpConfig.request_timeout" :min="1" :max="300" style="width: 100%;" /></a-form-item>
                  </a-col>
                  <a-col :xs="24" :md="12">
                    <a-form-item label="客户端可访问的醒巡引擎 API 地址" extra="留空使用当前页面地址；远程连接建议使用 HTTPS。地址以 /api 结尾。">
                      <a-input v-model:value="mcpConfig.api_url" :placeholder="mcpDefaultApiUrl" />
                    </a-form-item>
                  </a-col>
                  <a-col :xs="24" :md="12">
                    <a-form-item label="独立 MCP 访问令牌" extra="保存后不再返回明文。生成新令牌并保存会使旧令牌失效，请先复制并妥善保存。">
                      <a-input-password v-model:value="mcpConfig.api_token" placeholder="生成或输入至少32位独立令牌" autocomplete="new-password" />
                      <a-button size="small" style="margin-top: 8px;" @click="generateMcpToken">生成新令牌</a-button>
                    </a-form-item>
                  </a-col>
                  <a-col :span="24" v-if="mcpConfig.transport === 'stdio'">
                    <a-form-item label="AI 客户端电脑上的 server.py 绝对路径" extra="将独立目录 mcp_plugin 复制到运行 AI 客户端的电脑；Windows 可将配置中的 python3 改为 python。">
                      <a-input v-model:value="mcpConfig.server_path" placeholder="例如 /home/user/xingxun/mcp_plugin/server.py 或 C:/xingxun/mcp_plugin/server.py" />
                    </a-form-item>
                  </a-col>
                </a-row>
                <a-form-item label="客户端配置">
                  <div style="margin-bottom: 8px; color: #666;">以下为通用 mcpServers JSON 配置。已隐藏的令牌需要重新输入；支持自定义请求头的客户端可使用远程连接，其余使用 stdio。</div>
                  <a-textarea :value="mcpClientConfigText" :rows="12" readonly />
                  <a-button size="small" style="margin-top: 8px;" @click="copyMcpClientConfig">复制客户端配置</a-button>
                </a-form-item>
              </a-card>
            </a-form>
            <div class="save-bar"><a-button type="primary" :disabled="!loaded || loading" :loading="saving" @click="saveConfig('mcp_config')">保存 MCP 配置</a-button></div>
          </a-tab-pane>
        </a-tabs>
      </fieldset>
    </a-spin>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue';
import { message } from 'ant-design-vue';
import request from '@/utils/request';

const activeTab = ref('domain');
const loading = ref(false);
const saving = ref(false);
const loaded = ref(false);
const loadError = ref('');
const domainConfig = ref({});
const mcpConfig = ref({ enable: false, transport: 'stdio', api_url: '', api_token: '', server_path: '', request_timeout: 30 });

const loadConfig = async () => {
  loading.value = true;
  loaded.value = false;
  loadError.value = '';
  try {
    const res = await request.get('/api/system_config/general');
    if (res.code !== 200 || !res.data) throw new Error(res.message || '读取插件配置失败');
    domainConfig.value = res.data.query_plugin_config || {};
    mcpConfig.value = { ...mcpConfig.value, ...(res.data.mcp_config || {}) };
    loaded.value = true;
  } catch (error) {
    loadError.value = error.message || '读取插件配置失败，请重试';
  } finally {
    loading.value = false;
  }
};

const saveConfig = async (key) => {
  if (!loaded.value || loading.value || saving.value) return;
  saving.value = true;
  try {
    // 每次仅保存当前插件分组，保留其他分组及系统配置。
    const value = key === 'mcp_config' ? mcpConfig.value : domainConfig.value;
    const res = await request.post('/api/system_config/general', { [key]: value });
    if (res.code !== 200) throw new Error(res.message || '保存插件配置失败');
    message.success(key === 'mcp_config' ? 'MCP 配置已保存' : '域名插件配置已保存');
  } catch (error) {
    message.error(error.message || '保存插件配置失败');
  } finally {
    saving.value = false;
  }
};

const mcpDefaultApiUrl = window.location.origin + '/api';
const generateMcpToken = () => {
  const bytes = new Uint8Array(32);
  window.crypto.getRandomValues(bytes);
  mcpConfig.value.api_token = Array.from(bytes, value => value.toString(16).padStart(2, '0')).join('');
  message.info('新令牌已生成，保存配置后生效，请先复制客户端配置');
};

const mcpClientConfigText = computed(() => {
  const cfg = mcpConfig.value || {};
  const token = cfg.api_token && cfg.api_token !== '********' ? cfg.api_token : '请填入已保存的MCP令牌';
  const endpoint = (cfg.api_url || mcpDefaultApiUrl).replace(/\/+$/, '') + '/mcp';
  if (cfg.transport === 'stdio') {
    return JSON.stringify({ mcpServers: { xingxun: {
      command: 'python3',
      args: [cfg.server_path || '请填入客户端电脑上的server.py绝对路径'],
      env: { XINGXUN_MCP_URL: endpoint, XINGXUN_MCP_TOKEN: token, XINGXUN_MCP_TIMEOUT: String(cfg.request_timeout || 30) }
    } } }, null, 2);
  }
  return JSON.stringify({ mcpServers: { xingxun: {
    url: endpoint, headers: { Authorization: 'Bearer ' + token }
  } } }, null, 2);
});

const copyMcpClientConfig = async () => {
  const cfg = mcpConfig.value;
  if (!cfg.api_token || cfg.api_token === '********') {
    message.warning('请重新输入已保存的令牌，或生成新令牌并保存，再复制配置');
    return;
  }
  if (cfg.transport === 'stdio' && !/^(?:\/|[A-Za-z]:[\\/])/.test(cfg.server_path || '')) {
    message.warning('请填写 AI 客户端电脑上的脚本绝对路径');
    return;
  }
  try {
    await navigator.clipboard.writeText(mcpClientConfigText.value);
    message.success('客户端配置已复制；请确保页面配置已保存');
  } catch (error) {
    message.error('复制失败，请手动复制文本框内容');
  }
};

onMounted(loadConfig);
</script>

<style scoped>
.plugin-page { padding: 24px; }
.plugin-heading h1 { font-size: 22px; font-weight: 650; margin: 0 0 8px; color: var(--xx-text); }
.plugin-heading p, .plugin-description { color: var(--xx-text-muted); line-height: 1.7; }
.plugin-fields { border: 0; padding: 0; margin: 0; min-width: 0; }
.plugin-fields:disabled { pointer-events: none; opacity: .65; }
.load-error { margin-block: 16px; }
.save-bar { display: flex; justify-content: flex-end; padding-block: 16px; }
@media (max-width: 640px) { .plugin-page { padding: 14px; } }
</style>
