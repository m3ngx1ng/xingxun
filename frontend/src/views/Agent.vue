<template>
  <div class="agent-page">
    <header class="page-heading">
      <div><h1>醒巡 Agent</h1><p>对话式查询平台已有任务与资产结果；本版本仅执行只读查询。</p></div>
      <a-button type="primary" @click="newSession">新建对话</a-button>
    </header>

    <a-alert type="info" show-icon message="当前首版只读取醒巡现有数据，不会扫描目标、发送目标请求或运行命令。请勿在提示词中填写密钥。" />

    <div class="agent-layout">
      <aside class="session-panel">
        <div class="panel-heading"><strong>最近对话</strong><a-button size="small" @click="loadSessions">刷新</a-button></div>
        <button v-for="item in sessions" :key="item.session_id" class="session-item" :class="{ active: item.session_id === selectedId }" @click="openSession(item.session_id)">
          <strong>{{ item.title }}</strong>
          <span>{{ item.task_id ? `任务 ${item.task_id}` : '平台对话' }} · {{ item.message_count }} 条消息</span>
        </button>
        <a-empty v-if="!loadingSessions && !sessions.length" description="还没有对话" />
      </aside>

      <main class="chat-panel">
        <div v-if="!selectedId" class="empty-chat"><a-empty description="创建对话后开始查询醒巡平台资源"><a-button type="primary" @click="newSession">开始对话</a-button></a-empty></div>
        <template v-else>
          <div class="chat-toolbar"><strong>{{ currentTitle }}</strong><span v-if="currentTaskId">关联任务：{{ currentTaskId }}</span></div>
          <div ref="messageList" class="message-list">
            <div v-if="!messages.length" class="welcome">
              <h2>你好，我是醒巡 Agent</h2>
              <p>我可以查看现有任务摘要、任务统计，以及任务内的资产和扫描结果摘要。</p>
              <p>例如：“列出最近完成的任务”“查看任务 ID ……”</p>
            </div>
            <article v-for="(item, index) in messages" :key="`${index}-${item.created_at || ''}`" class="message" :class="item.role">
              <span class="message-role">{{ item.role === 'user' ? '你' : 'Agent' }}</span>
              <div class="message-content">{{ item.content }}</div>
            </article>
            <article v-if="sending" class="message assistant"><span class="message-role">Agent</span><div class="message-content">正在查询并整理……</div></article>
          </div>
          <form class="composer" @submit.prevent="sendMessage">
            <a-textarea v-model:value="draft" :disabled="sending" :maxlength="4000" :auto-size="{ minRows: 2, maxRows: 6 }" placeholder="输入消息。Agent 只能读取你有权访问的醒巡平台任务数据。" @pressEnter="onComposerEnter" />
            <div class="composer-footer"><span>{{ draft.length }} / 4000</span><a-button type="primary" html-type="submit" :loading="sending" :disabled="!draft.trim()">发送</a-button></div>
          </form>
        </template>
      </main>
    </div>

    <a-card title="模型与助手设置" class="settings-panel">
      <template #extra><a-switch v-model:checked="config.enabled" checked-children="已启用" un-checked-children="未启用" /></template>
      <a-form layout="vertical">
        <a-row :gutter="16">
          <a-col :xs="24" :md="12"><a-form-item label="OpenAI 兼容服务地址"><a-input v-model:value="config.base_url" placeholder="https://api.example.com/v1" /></a-form-item></a-col>
          <a-col :xs="24" :md="12"><a-form-item label="模型名称"><a-input v-model:value="config.model" placeholder="模型服务提供的模型 ID" /></a-form-item></a-col>
        </a-row>
        <a-form-item label="API 密钥"><a-input-password v-model:value="config.api_key" :placeholder="config.api_key_configured ? '已配置；留空或保持掩码表示不修改' : '输入模型 API 密钥'" autocomplete="new-password" /></a-form-item>
        <a-form-item label="系统提示词补充"><a-textarea v-model:value="config.system_prompt" :maxlength="8000" :rows="4" placeholder="可选。平台固定的只读和安全规则始终生效。" /></a-form-item>
        <a-button type="primary" :loading="savingConfig" @click="saveConfig">保存助手配置</a-button>
      </a-form>
    </a-card>

    <a-modal v-model:open="taskPickerOpen" title="关联醒巡任务（可选）" :confirm-loading="creating" @ok="createSession" ok-text="创建对话" cancel-text="暂不关联任务">
      <a-alert type="info" show-icon message="关联任务只会提供任务摘要，Agent 仍只能通过只读工具读取平台已有数据。" />
      <a-form layout="vertical" style="margin-top: 16px"><a-form-item label="任务 ID"><a-input v-model:value="taskIdDraft" placeholder="粘贴醒巡任务 24 位 ID；留空则创建普通对话" /></a-form-item></a-form>
    </a-modal>
  </div>
</template>

<script setup>
import { computed, nextTick, onMounted, ref } from 'vue';
import { useRoute } from 'vue-router';
import { message } from 'ant-design-vue';
import request from '@/utils/request';

const route = useRoute();
const sessions = ref([]);
const messages = ref([]);
const selectedId = ref('');
const loadingSessions = ref(false);
const sending = ref(false);
const savingConfig = ref(false);
const creating = ref(false);
const draft = ref('');
const messageList = ref(null);
const taskPickerOpen = ref(false);
const taskIdDraft = ref('');
const currentTaskId = ref('');
const config = ref({ provider: 'openai_compatible', base_url: '', model: '', api_key: '', api_key_configured: false, system_prompt: '', enabled: false });
const currentTitle = computed(() => sessions.value.find(item => item.session_id === selectedId.value)?.title || '新对话');

const loadConfig = async () => {
  const result = await request.get('/agent/config');
  if (result.code !== 200) throw new Error(result.message || '读取 Agent 设置失败');
  config.value = { ...config.value, ...result.data, api_key: result.data.api_key || '' };
};
const loadSessions = async () => {
  loadingSessions.value = true;
  try {
    const result = await request.get('/agent/sessions');
    if (result.code !== 200) throw new Error(result.message || '读取对话列表失败');
    sessions.value = result.data || [];
  } catch (error) { message.error(error.message || '读取对话列表失败'); }
  finally { loadingSessions.value = false; }
};
const openSession = async id => {
  try {
    const result = await request.get(`/agent/sessions/${id}`);
    if (result.code !== 200) throw new Error(result.message || '读取对话失败');
    selectedId.value = id;
    messages.value = result.data.messages || [];
    currentTaskId.value = result.data.task_id || '';
    await scrollBottom();
  } catch (error) { message.error(error.message || '读取对话失败'); }
};
const scrollBottom = async () => {
  await nextTick();
  if (messageList.value) messageList.value.scrollTop = messageList.value.scrollHeight;
};
const newSession = () => {
  taskIdDraft.value = typeof route.query.task_id === 'string' ? route.query.task_id : '';
  taskPickerOpen.value = true;
};
const createSession = async () => {
  creating.value = true;
  try {
    const body = {};
    if (taskIdDraft.value.trim()) body.task_id = taskIdDraft.value.trim();
    const result = await request.post('/agent/sessions', body);
    if (result.code !== 200) throw new Error(result.message || '创建对话失败');
    taskPickerOpen.value = false;
    await loadSessions();
    await openSession(result.data.session_id);
  } catch (error) { message.error(error.message || '创建对话失败'); }
  finally { creating.value = false; }
};
const sendMessage = async () => {
  const text = draft.value.trim();
  if (!selectedId.value || !text || sending.value) return;
  messages.value.push({ role: 'user', content: text, created_at: new Date().toISOString() });
  draft.value = '';
  sending.value = true;
  await scrollBottom();
  try {
    const result = await request.post(`/agent/sessions/${selectedId.value}/chat`, { message: text }, { timeout: 120000 });
    if (result.code !== 200) throw new Error(result.message || 'Agent 回复失败');
    messages.value.push({ role: 'assistant', content: result.data.answer, created_at: result.data.created_at });
    await loadSessions();
  } catch (error) {
    messages.value.pop();
    draft.value = text;
    message.error(error.message || 'Agent 回复失败');
  } finally { sending.value = false; await scrollBottom(); }
};
const onComposerEnter = event => { if (!event.shiftKey) { event.preventDefault(); sendMessage(); } };
const saveConfig = async () => {
  savingConfig.value = true;
  try {
    const result = await request.post('/agent/config', config.value);
    if (result.code !== 200) throw new Error(result.message || '保存助手设置失败');
    config.value = { ...config.value, ...result.data, api_key: result.data.api_key || '' };
    message.success('Agent 设置已保存');
  } catch (error) { message.error(error.message || '保存助手设置失败'); }
  finally { savingConfig.value = false; }
};
onMounted(async () => {
  await Promise.allSettled([loadConfig().catch(error => message.error(error.message || '读取助手设置失败')), loadSessions()]);
  if (typeof route.query.task_id === 'string' && /^[0-9a-fA-F]{24}$/.test(route.query.task_id)) newSession();
});
</script>

<style scoped>
.agent-page { display: grid; gap: 16px; padding: 24px; }
.page-heading, .panel-heading, .chat-toolbar, .composer-footer { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.page-heading h1 { margin: 0 0 4px; font-size: 22px; color: var(--xx-text); }
.page-heading p, .chat-toolbar span { margin: 0; color: var(--xx-text-muted); }
.agent-layout { display: grid; grid-template-columns: minmax(210px, 270px) minmax(0, 1fr); min-height: 470px; border: 1px solid var(--xx-border); border-radius: 8px; overflow: hidden; background: #fff; }
.session-panel { padding: 14px; border-right: 1px solid var(--xx-border); overflow: auto; }
.panel-heading { margin-bottom: 12px; }
.session-item { display: grid; gap: 5px; width: 100%; padding: 11px; margin-bottom: 6px; text-align: left; border: 0; border-radius: 6px; background: transparent; cursor: pointer; }
.session-item:hover, .session-item.active { background: #eaf6f5; }
.session-item strong { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--xx-text); }
.session-item span { font-size: 12px; color: var(--xx-text-muted); }
.chat-panel { min-width: 0; display: flex; flex-direction: column; }
.chat-toolbar { min-height: 48px; padding: 0 18px; border-bottom: 1px solid var(--xx-border); color: var(--xx-text); }
.message-list { flex: 1; min-height: 280px; max-height: 480px; overflow-y: auto; padding: 18px; }
.welcome, .empty-chat { margin: auto; align-self: center; text-align: center; color: var(--xx-text-muted); }
.welcome h2 { color: var(--xx-text); }
.message { max-width: 88%; margin: 0 0 16px; padding: 10px 13px; border-radius: 8px; background: #f1f5f9; }
.message.user { margin-left: auto; background: #e7f5f3; }
.message-role { display: block; margin-bottom: 5px; font-size: 12px; font-weight: 600; color: var(--xx-text-muted); }
.message-content { white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.7; color: var(--xx-text); }
.composer { padding: 12px 16px; border-top: 1px solid var(--xx-border); }
.composer-footer { margin-top: 8px; color: var(--xx-text-muted); font-size: 12px; }
.empty-chat { display: grid; min-height: 360px; }
.settings-panel { background: #fff; }
@media (max-width: 760px) { .agent-page { padding: 14px; } .agent-layout { grid-template-columns: 1fr; } .session-panel { max-height: 180px; border-right: 0; border-bottom: 1px solid var(--xx-border); } .message { max-width: 98%; } }
</style>
