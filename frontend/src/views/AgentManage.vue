<template>
  <div class="manage-page">
    <header class="manage-heading">
      <div>
        <h1>智能体运营</h1>
        <p>智能体定义与版本、发现复核、自动触发、能力注册与授权范围，集中在这里维护。</p>
      </div>
      <a-button @click="refreshAll" :loading="loading">刷新</a-button>
    </header>

    <a-tabs v-model:activeKey="activeTab" @change="onTabChange">
      <!-- 定义与版本 -->
      <a-tab-pane key="definitions" tab="智能体定义">
        <div class="toolbar">
          <span class="hint">定义保存的是草稿，发布后生成不可变版本；运行时会固定使用发布版本。</span>
          <a-space>
            <a-button @click="openDefinition()">新建定义</a-button>
            <a-button type="primary" @click="openDefinition(selectedDefinition)" :disabled="!selectedDefinition">编辑选中</a-button>
          </a-space>
        </div>
        <a-table :columns="definitionColumns" :data-source="definitions" :loading="loading"
          row-key="id" size="middle" :pagination="false"
          :customRow="row => ({ onClick: () => (selectedDefinition = row) })"
          :row-class-name="row => (row.id === selectedDefinition?.id ? 'row-active' : '')">
          <template #bodyCell="{ column, record }">
            <template v-if="column.key === 'status'">
              <a-tag :color="record.published_version ? 'green' : 'default'">
                {{ record.published_version ? `已发布 v${record.published_version}` : '未发布' }}
              </a-tag>
            </template>
            <template v-else-if="column.key === 'scope'">
              <span class="hint">
                技能 {{ record.draft.skills?.length || 0 }} · 能力 {{ record.draft.capabilities?.length || 0 }}
                · 外部工具 {{ record.draft.mcp_servers?.length || 0 }}
              </span>
            </template>
            <template v-else-if="column.key === 'action'">
              <a-space>
                <a @click.stop="publishDefinition(record)">发布</a>
                <a @click.stop="showVersions(record)">版本</a>
                <a-popconfirm title="删除定义及其历史版本？" ok-text="删除" cancel-text="取消" @confirm="removeDefinition(record)">
                  <a style="color:#d4380d" @click.stop>删除</a>
                </a-popconfirm>
              </a-space>
            </template>
          </template>
        </a-table>
      </a-tab-pane>

      <!-- 发现复核 -->
      <a-tab-pane key="findings" tab="发现复核">
        <div class="stat-row">
          <div class="stat-card"><span>待复核</span><strong>{{ findingSummary.open || 0 }}</strong></div>
          <div class="stat-card"><span>已确认</span><strong>{{ findingSummary.by_status?.confirmed || 0 }}</strong></div>
          <div class="stat-card"><span>误报</span><strong>{{ findingSummary.by_status?.rejected || 0 }}</strong></div>
          <div class="stat-card"><span>严重 + 高危</span><strong>{{ (findingSummary.by_severity?.critical || 0) + (findingSummary.by_severity?.high || 0) }}</strong></div>
        </div>
        <div class="toolbar">
          <a-space wrap>
            <a-select v-model:value="findingFilter.status" style="width: 150px" @change="loadFindings">
              <a-select-option value="">全部状态</a-select-option>
              <a-select-option value="open">待处理（新发现+待复核）</a-select-option>
              <a-select-option v-for="item in findingStatusOptions" :key="item.value" :value="item.value">{{ item.label }}</a-select-option>
            </a-select>
            <a-select v-model:value="findingFilter.severity" style="width: 130px" allow-clear placeholder="严重级别" @change="loadFindings">
              <a-select-option v-for="item in severityOptions" :key="item.value" :value="item.value">{{ item.label }}</a-select-option>
            </a-select>
            <a-input-search v-model:value="findingFilter.keyword" placeholder="标题、目标或类别" style="width: 240px" @search="loadFindings" />
          </a-space>
          <span class="hint">共 {{ findingTotal }} 条</span>
        </div>
        <a-table :columns="findingColumns" :data-source="findings" :loading="loading"
          row-key="id" size="middle" :pagination="{ current: findingFilter.page, pageSize: findingFilter.size, total: findingTotal, onChange: changeFindingPage }">
          <template #bodyCell="{ column, record }">
            <template v-if="column.key === 'severity'">
              <a-tag :color="severityColor(record.severity)">{{ severityLabel(record.severity) }}</a-tag>
            </template>
            <template v-else-if="column.key === 'status'">
              <a-tag :color="findingStatusColor(record.status)">{{ record.status_label }}</a-tag>
              <a-tag v-if="record.repeat_count > 1" color="orange">×{{ record.repeat_count }}</a-tag>
            </template>
            <template v-else-if="column.key === 'action'">
              <a @click="openReview(record)">复核</a>
            </template>
          </template>
        </a-table>
      </a-tab-pane>

      <!-- 触发规则 -->
      <a-tab-pane key="triggers" tab="自动触发">
        <div class="toolbar">
          <span class="hint">扫描任务结束后自动发起一次分析；同一任务有次数与间隔限制，重复回调不会重复执行。</span>
          <a-button type="primary" @click="openTrigger()">新建规则</a-button>
        </div>
        <a-table :columns="triggerColumns" :data-source="triggers" :loading="loading" row-key="id" size="middle" :pagination="false">
          <template #bodyCell="{ column, record }">
            <template v-if="column.key === 'types'">
              <a-tag v-for="item in record.task_types" :key="item">{{ taskTypeLabel(item) }}</a-tag>
              <span v-if="!record.task_types.length" class="hint">全部任务</span>
            </template>
            <template v-else-if="column.key === 'enabled'">
              <a-tag :color="record.enabled ? 'green' : 'default'">{{ record.enabled ? '启用' : '停用' }}</a-tag>
            </template>
            <template v-else-if="column.key === 'action'">
              <a-space>
                <a @click="openTrigger(record)">编辑</a>
                <a @click="manualTrigger(record)">试运行</a>
                <a-popconfirm title="删除该触发规则？" ok-text="删除" cancel-text="取消" @confirm="removeTrigger(record)">
                  <a style="color:#d4380d">删除</a>
                </a-popconfirm>
              </a-space>
            </template>
          </template>
        </a-table>
        <a-divider orientation="left">最近触发记录</a-divider>
        <a-table :columns="outboxColumns" :data-source="outbox" size="small" row-key="id" :pagination="false">
          <template #bodyCell="{ column, record }">
            <template v-if="column.key === 'status'">
              <a-tag :color="outboxColor(record.status)">{{ record.status }}</a-tag>
            </template>
            <template v-else-if="column.key === 'error'">
              <span class="hint">{{ record.error || '-' }}</span>
            </template>
          </template>
        </a-table>
      </a-tab-pane>

      <!-- 能力注册 -->
      <a-tab-pane key="capabilities" tab="能力注册">
        <div class="toolbar">
          <span class="hint">风险等级由平台判定：只读不触达目标，受控探测需有效授权，写入只影响平台自身发现库。</span>
        </div>
        <a-table :columns="capabilityColumns" :data-source="capabilities" :loading="loading" row-key="key" size="middle"
          :pagination="{ pageSize: 20 }">
          <template #bodyCell="{ column, record }">
            <template v-if="column.key === 'kind'">
              <a-tag>{{ record.kind_label }}</a-tag>
            </template>
            <template v-else-if="column.key === 'group'">
              <span class="hint">{{ record.group_label || '-' }}</span>
            </template>
            <template v-else-if="column.key === 'risk'">
              <a-tag :color="record.risk === 'readonly' ? 'green' : record.risk === 'write' ? 'blue' : 'orange'">
                {{ record.risk_label }}
              </a-tag>
            </template>
            <template v-else-if="column.key === 'enabled'">
              <a-switch :checked="record.enabled" size="small" @change="checked => toggleCapability(record, { enabled: checked })" />
            </template>
            <template v-else-if="column.key === 'approval'">
              <a-switch :checked="record.requires_approval" size="small" @change="checked => toggleCapability(record, { requires_approval: checked })" />
            </template>
          </template>
        </a-table>
      </a-tab-pane>

      <!-- 授权管理 -->
      <a-tab-pane key="authorizations" tab="授权范围">
        <div class="mode-card">
          <div>
            <strong>全授权模式（Hack 模式）</strong>
            <p class="hint">开启后不再校验目标范围，任意目标都可被主动测试；适合已获得完整授权的演练场景，请谨慎使用。</p>
          </div>
          <a-switch :checked="authMode === 'full'" :loading="authModeSaving"
            checked-children="全授权" un-checked-children="按范围" @change="switchAuthMode" />
        </div>
        <div class="toolbar">
          <span class="hint">受控探测只对生效中、且在时间窗与范围内目标放行；提交后需在下方审批。</span>
          <a-button type="primary" @click="openAuthorization()">提交授权</a-button>
        </div>
        <a-table :columns="authorizationColumns" :data-source="authorizations" :loading="loading" row-key="id" size="middle" :pagination="false">
          <template #bodyCell="{ column, record }">
            <template v-if="column.key === 'targets'">
              <div class="hint" style="max-width: 320px; white-space: pre-wrap;">{{ targetsText(record.targets) }}</div>
            </template>
            <template v-else-if="column.key === 'window'">
              <div class="hint">{{ record.window_start || '即时' }} ~ {{ record.window_end }}</div>
            </template>
            <template v-else-if="column.key === 'status'">
              <a-tag :color="authStatusColor(record.status)">{{ record.status_label }}</a-tag>
              <div class="hint">已用 {{ record.used_requests }}<span v-if="record.max_requests"> / {{ record.max_requests }}</span></div>
            </template>
            <template v-else-if="column.key === 'action'">
              <a-space>
                <a v-if="record.status !== 'active' && record.status !== 'revoked'" @click="approveAuthorization(record)">审批</a>
                <a v-if="record.status === 'active'" style="color:#d4380d" @click="revokeAuthorization(record)">撤销</a>
                <a-popconfirm v-if="record.status !== 'active'" title="删除该授权记录？" ok-text="删除" cancel-text="取消" @confirm="removeAuthorization(record)">
                  <a style="color:#d4380d">删除</a>
                </a-popconfirm>
              </a-space>
            </template>
          </template>
        </a-table>
      </a-tab-pane>

      <!-- 用量统计 -->
      <a-tab-pane key="usage" tab="用量与预算">
        <div class="toolbar">
          <a-space>
            <a-select v-model:value="usageDays" style="width: 130px" @change="loadUsage">
              <a-select-option :value="7">最近 7 天</a-select-option>
              <a-select-option :value="30">最近 30 天</a-select-option>
              <a-select-option :value="90">最近 90 天</a-select-option>
            </a-select>
          </a-space>
          <span class="hint">
            今日已用 {{ usage.quota?.used || 0 }} token
            <template v-if="usage.quota?.limit">（上限 {{ usage.quota.limit }}）</template>
            <template v-else>（未设置上限）</template>
          </span>
        </div>
        <div class="stat-row">
          <div class="stat-card"><span>运行次数</span><strong>{{ usage.totals?.runs || 0 }}</strong></div>
          <div class="stat-card"><span>输入 token</span><strong>{{ usage.totals?.prompt_tokens || 0 }}</strong></div>
          <div class="stat-card"><span>输出 token</span><strong>{{ usage.totals?.completion_tokens || 0 }}</strong></div>
          <div class="stat-card"><span>估算费用（元）</span><strong>{{ usage.totals?.cost || 0 }}</strong></div>
        </div>
        <a-table :columns="usageColumns" :data-source="usage.daily || []" size="small" row-key="day" :pagination="false" />
      </a-tab-pane>
    </a-tabs>

    <!-- 定义编辑 -->
    <a-drawer v-model:open="definitionDrawer" :title="definitionForm.id ? '编辑智能体定义' : '新建智能体定义'" width="640">
      <a-form layout="vertical">
        <a-form-item label="名称">
          <a-input v-model:value="definitionForm.name" :maxlength="32" placeholder="例如 漏洞研判助手" />
        </a-form-item>
        <a-form-item label="说明">
          <a-input v-model:value="definitionForm.description" :maxlength="300" placeholder="这个智能体负责什么" />
        </a-form-item>
        <a-form-item label="内置提示词模板" extra="留空跟随全局设置；填写自定义正文时以自定义为准。">
          <a-select v-model:value="definitionForm.draft.prompt_mode" allow-clear placeholder="跟随全局设置">
            <a-select-option value="standard">标准分析</a-select-option>
            <a-select-option value="hack">渗透测试</a-select-option>
          </a-select>
        </a-form-item>
        <a-form-item extra="留空表示使用所选内置模板；技能索引由系统自动追加。可先填入内置正文再按需修改。">
          <template #label>
            <span>系统提示词</span>
            <a style="margin-left: 10px; font-weight: 400;" @click="fillBuiltinPrompt">填入内置正文</a>
          </template>
          <a-textarea v-model:value="definitionForm.draft.system_prompt" :auto-size="{ minRows: 6, maxRows: 16 }" />
        </a-form-item>
        <a-form-item label="可用技能" extra="不选表示不暴露任何技能。">
          <a-select v-model:value="definitionForm.draft.skills" mode="multiple" allow-clear placeholder="选择技能">
            <a-select-option v-for="item in skillOptions" :key="item.name" :value="item.name">{{ item.name }}</a-select-option>
          </a-select>
        </a-form-item>
        <a-form-item label="可用能力" extra="勾选能力组即可覆盖组内全部工具；需要精细控制时再展开具体工具。留空表示不开放任何能力。">
          <a-select v-model:value="definitionForm.draft.capabilities" mode="multiple" allow-clear
            placeholder="选择能力组或具体工具">
            <a-select-opt-group label="能力组（推荐）">
              <a-select-option v-for="item in groupOptions" :key="item.value" :value="item.value">
                {{ item.label }}
              </a-select-option>
            </a-select-opt-group>
            <a-select-opt-group label="具体工具">
              <a-select-option v-for="item in capabilityOptions" :key="item.value" :value="item.value">
                {{ item.label }}
              </a-select-option>
            </a-select-opt-group>
          </a-select>
        </a-form-item>
        <a-form-item label="外部 MCP 工具" extra="只列出已配置的外部服务名称。">
          <a-select v-model:value="definitionForm.draft.mcp_servers" mode="multiple" allow-clear placeholder="选择外部服务">
            <a-select-option v-for="name in mcpNames" :key="name" :value="name">{{ name }}</a-select-option>
          </a-select>
        </a-form-item>
        <a-row :gutter="[12, 0]">
          <a-col :span="12">
            <a-form-item label="模型（留空用全局）"><a-input v-model:value="definitionForm.draft.model" /></a-form-item>
          </a-col>
          <a-col :span="12">
            <a-form-item label="温度（留空用全局）">
              <a-input-number v-model:value="definitionForm.draft.temperature" :min="0" :max="2" :step="0.1" style="width: 100%" />
            </a-form-item>
          </a-col>
        </a-row>
      </a-form>
      <div class="drawer-footer">
        <a-button @click="definitionDrawer = false">取消</a-button>
        <a-button type="primary" :loading="saving" @click="saveDefinition">保存草稿</a-button>
      </div>
    </a-drawer>

    <!-- 版本列表 -->
    <a-modal v-model:open="versionVisible" title="历史版本" :footer="null" width="720">
      <a-table :columns="versionColumns" :data-source="versions" size="small" row-key="id" :pagination="false">
        <template #bodyCell="{ column, record }">
          <template v-if="column.key === 'note'"><span class="hint">{{ record.note || '-' }}</span></template>
        </template>
      </a-table>
    </a-modal>

    <!-- 复核 -->
    <a-modal v-model:open="reviewVisible" title="复核发现" :confirm-loading="saving" ok-text="提交复核" cancel-text="取消" @ok="submitReview">
      <div v-if="reviewTarget" class="review-box">
        <p><strong>{{ reviewTarget.title }}</strong></p>
        <p class="hint">目标：{{ reviewTarget.target }} · 级别：{{ severityLabel(reviewTarget.severity) }}</p>
        <p class="hint" style="white-space: pre-wrap;">{{ reviewTarget.summary }}</p>
      </div>
      <a-form layout="vertical">
        <a-form-item label="复核结论">
          <a-select v-model:value="reviewForm.status">
            <a-select-option value="confirmed">已确认</a-select-option>
            <a-select-option value="unverifiable">无法确认</a-select-option>
            <a-select-option value="rejected">误报</a-select-option>
            <a-select-option value="duplicate">重复</a-select-option>
          </a-select>
        </a-form-item>
        <a-form-item label="原因（判定为误报、重复或无法确认时必填）">
          <a-textarea v-model:value="reviewForm.reason" :maxlength="1000" :auto-size="{ minRows: 3, maxRows: 8 }" />
        </a-form-item>
      </a-form>
    </a-modal>

    <!-- 触发规则编辑 -->
    <a-drawer v-model:open="triggerDrawer" :title="triggerForm.id ? '编辑触发规则' : '新建触发规则'" width="560">
      <a-form layout="vertical">
        <a-form-item label="规则名称"><a-input v-model:value="triggerForm.name" :maxlength="32" /></a-form-item>
        <a-form-item label="使用智能体定义（留空用内置）">
          <a-select v-model:value="triggerForm.definition_id" allow-clear placeholder="选择定义">
            <a-select-option v-for="item in definitions" :key="item.id" :value="item.id">
              {{ item.name }}{{ item.published_version ? `（v${item.published_version}）` : '（未发布）' }}
            </a-select-option>
          </a-select>
        </a-form-item>
        <a-form-item label="任务类型" extra="不选表示全部任务。">
          <a-select v-model:value="triggerForm.task_types" mode="multiple" allow-clear>
            <a-select-option v-for="item in triggerTaskTypes" :key="item.value" :value="item.value">{{ item.label }}</a-select-option>
          </a-select>
        </a-form-item>
        <a-form-item label="提示词模板" extra="可用占位符：{task_id}、{task_name}、{target}">
          <a-textarea v-model:value="triggerForm.prompt_template" :auto-size="{ minRows: 5, maxRows: 12 }" />
        </a-form-item>
        <a-row :gutter="[12, 0]">
          <a-col :span="12">
            <a-form-item label="最短间隔（秒）">
              <a-input-number v-model:value="triggerForm.throttle_seconds" :min="0" :max="86400" style="width: 100%" />
            </a-form-item>
          </a-col>
          <a-col :span="12">
            <a-form-item label="同一任务最多次数">
              <a-input-number v-model:value="triggerForm.max_runs_per_task" :min="1" :max="5" style="width: 100%" />
            </a-form-item>
          </a-col>
        </a-row>
        <a-form-item label="运行结束后推送结果">
          <a-switch v-model:checked="triggerForm.notify" />
        </a-form-item>
        <a-form-item label="启用">
          <a-switch v-model:checked="triggerForm.enabled" />
        </a-form-item>
      </a-form>
      <div class="drawer-footer">
        <a-button @click="triggerDrawer = false">取消</a-button>
        <a-button type="primary" :loading="saving" @click="saveTrigger">保存</a-button>
      </div>
    </a-drawer>

    <!-- 授权编辑 -->
    <a-drawer v-model:open="authorizationDrawer" title="提交授权" width="600">
      <a-alert type="warning" show-icon style="margin-bottom: 14px"
        message="只登记确已获得书面授权的目标；平台会拒绝回环、私网与保留地址，受控探测前还会再次解析校验。" />
      <a-form layout="vertical">
        <a-form-item label="授权名称"><a-input v-model:value="authorizationForm.name" :maxlength="64" /></a-form-item>
        <a-form-item label="申请人"><a-input v-model:value="authorizationForm.requester" :maxlength="32" placeholder="留空默认当前账号" /></a-form-item>
        <a-form-item label="生效时间（留空表示立即）">
          <a-input v-model:value="authorizationForm.window_start" placeholder="YYYY-MM-DD HH:MM:SS" />
        </a-form-item>
        <a-form-item label="失效时间（必填）">
          <a-input v-model:value="authorizationForm.window_end" placeholder="YYYY-MM-DD HH:MM:SS" />
        </a-form-item>
        <a-form-item label="授权域名（每行一个）">
          <a-textarea v-model:value="authorizationForm.domains" :auto-size="{ minRows: 3, maxRows: 8 }" placeholder="example.com" />
        </a-form-item>
        <a-form-item label="授权 IP（每行一个）">
          <a-textarea v-model:value="authorizationForm.ips" :auto-size="{ minRows: 2, maxRows: 6 }" />
        </a-form-item>
        <a-form-item label="授权网段（CIDR，每行一个）">
          <a-textarea v-model:value="authorizationForm.cidrs" :auto-size="{ minRows: 2, maxRows: 6 }" placeholder="203.0.113.0/24" />
        </a-form-item>
        <a-form-item label="授权 URL（每行一个）">
          <a-textarea v-model:value="authorizationForm.urls" :auto-size="{ minRows: 2, maxRows: 6 }" />
        </a-form-item>
        <a-row :gutter="[12, 0]">
          <a-col :span="12">
            <a-form-item label="请求上限（0 不限）">
              <a-input-number v-model:value="authorizationForm.max_requests" :min="0" :max="100000" style="width: 100%" />
            </a-form-item>
          </a-col>
          <a-col :span="12">
            <a-form-item label="可用能力（不选表示受控能力全部可用）">
              <a-select v-model:value="authorizationForm.capabilities" mode="multiple" allow-clear :options="controlledOptions" />
            </a-form-item>
          </a-col>
        </a-row>
        <a-form-item label="备注"><a-textarea v-model:value="authorizationForm.note" :maxlength="500" :auto-size="{ minRows: 2, maxRows: 5 }" /></a-form-item>
      </a-form>
      <div class="drawer-footer">
        <a-button @click="authorizationDrawer = false">取消</a-button>
        <a-button type="primary" :loading="saving" @click="saveAuthorization">提交</a-button>
      </div>
    </a-drawer>
    <!-- 试运行 -->
    <a-modal v-model:open="manualVisible" title="试运行触发规则" :confirm-loading="saving"
      ok-text="触发一次" cancel-text="取消" @ok="submitManual">
      <a-alert type="info" show-icon style="margin-bottom: 12px"
        :message="`规则：${manualTarget?.name || ''}`"
        description="填写一个已结束的任务 ID，本次会按规则发起一次分析；仍受次数与间隔限制。" />
      <a-input v-model:value="manualTaskId" placeholder="醒巡任务 24 位 ID" />
    </a-modal>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue';
import { useRoute } from 'vue-router';
import { message, Modal } from 'ant-design-vue';
import request from '@/utils/request';

const route = useRoute();
// 支持 /agentManage?tab=findings 直达指定页签（态势感知的 Agent 发现入口）。
const TAB_KEYS = ['definitions', 'findings', 'triggers', 'capabilities', 'authorizations', 'usage'];
const activeTab = ref(TAB_KEYS.includes(route.query.tab) ? route.query.tab : 'definitions');
const loading = ref(false);
const saving = ref(false);

const SEVERITY_OPTIONS = [
  { value: 'critical', label: '严重' },
  { value: 'high', label: '高危' },
  { value: 'medium', label: '中危' },
  { value: 'low', label: '低危' },
  { value: 'info', label: '提示' }
];
const FINDING_STATUS_OPTIONS = [
  { value: 'new', label: '新发现' },
  { value: 'pending_review', label: '待复核' },
  { value: 'confirmed', label: '已确认' },
  { value: 'rejected', label: '误报' },
  { value: 'duplicate', label: '重复' },
  { value: 'unverifiable', label: '无法确认' }
];
const severityOptions = SEVERITY_OPTIONS;
const findingStatusOptions = FINDING_STATUS_OPTIONS;

const severityLabel = value => SEVERITY_OPTIONS.find(item => item.value === value)?.label || value;
const severityColor = value => ({ critical: 'red', high: 'volcano', medium: 'gold', low: 'blue', info: 'default' }[value] || 'default');
const findingStatusColor = value => ({
  new: 'orange', pending_review: 'gold', confirmed: 'green',
  rejected: 'default', duplicate: 'default', unverifiable: 'blue'
}[value] || 'default');

// ---------------- 定义 ----------------
const definitions = ref([]);
const selectedDefinition = ref(null);
const definitionDrawer = ref(false);
const versionVisible = ref(false);
const versions = ref([]);
const skillOptions = ref([]);
const capabilityItems = ref([]);
const groups = ref([]);
const mcpNames = ref([]);
const definitionForm = reactive(emptyDefinition());

function emptyDefinition() {
  return {
    id: '', name: '', description: '',
    draft: {
      system_prompt: '', prompt_mode: '', skills: [], capabilities: [], mcp_servers: [],
      model: '', temperature: null
    }
  };
}

// 把当前所选内置模板（标准分析 / 渗透测试）的正文填入，用户可继续修改。
const fillBuiltinPrompt = async () => {
  try {
    const res = await request.get('/agent/prompts/builtin', {
      params: { mode: definitionForm.draft.prompt_mode || 'standard' }
    });
    if (res.code !== 200) throw new Error(res.message || '读取内置提示词失败');
    definitionForm.draft.system_prompt = res.data.content || '';
    message.success('已填入内置正文，可继续修改');
  } catch (error) {
    message.error(error.message || '读取内置提示词失败');
  }
};

const definitionColumns = [
  { title: '名称', dataIndex: 'name', key: 'name', width: 200 },
  { title: '状态', key: 'status', width: 150 },
  { title: '配置范围', key: 'scope' },
  { title: '更新时间', dataIndex: 'updated_at', key: 'updated_at', width: 170 },
  { title: '操作', key: 'action', width: 200 }
];
const versionColumns = [
  { title: '版本', dataIndex: 'version_no', key: 'version_no', width: 80 },
  { title: '说明', key: 'note' },
  { title: '发布人', dataIndex: 'published_by', key: 'published_by', width: 120 },
  { title: '发布时间', dataIndex: 'published_at', key: 'published_at', width: 170 }
];

const groupOptions = computed(() => groups.value.map(item => ({
  value: item.value,
  label: item.label
})));

const capabilityOptions = computed(() => capabilityItems.value
  .filter(item => item.kind === 'builtin' || item.kind === 'toolbox')
  .map(item => ({
    value: item.key,
    label: `${item.key}（${item.group_label || item.kind_label} · ${item.risk_label}）`
  })));
const controlledOptions = computed(() => {
  const items = capabilityItems.value.filter(item => item.kind === 'builtin' && item.risk !== 'readonly');
  if (!items.length) return [{ value: 'http_probe', label: 'http_probe' }];
  return items.map(item => ({ value: item.key, label: item.key }));
});

const loadDefinitions = async () => {
  const res = await request.get('/agent/definitions');
  if (res.code !== 200) throw new Error(res.message || '读取定义失败');
  definitions.value = res.data?.items || [];
  if (selectedDefinition.value) {
    selectedDefinition.value = definitions.value.find(item => item.id === selectedDefinition.value.id) || null;
  }
};

const openDefinition = record => {
  Object.assign(definitionForm, emptyDefinition());
  if (record) {
    definitionForm.id = record.id;
    definitionForm.name = record.name;
    definitionForm.description = record.description;
    Object.assign(definitionForm.draft, record.draft || {});
  }
  definitionDrawer.value = true;
};

const saveDefinition = async () => {
  saving.value = true;
  try {
    const payload = {
      id: definitionForm.id,
      name: definitionForm.name,
      description: definitionForm.description,
      draft: { ...definitionForm.draft }
    };
    const res = await request.post('/agent/definitions', payload);
    if (res.code !== 200) throw new Error(res.message || '保存失败');
    message.success('草稿已保存');
    definitionDrawer.value = false;
    await loadDefinitions();
  } catch (error) {
    message.error(error.message || '保存定义失败');
  } finally {
    saving.value = false;
  }
};

const publishDefinition = record => {
  Modal.confirm({
    title: `发布「${record.name}」`,
    content: '发布会把当前草稿固化为新版本，已提交的运行不受影响。',
    okText: '发布',
    cancelText: '取消',
    onOk: async () => {
      const res = await request.post(`/agent/definitions/${record.id}/publish`, { note: '' });
      if (res.code !== 200) throw new Error(res.message || '发布失败');
      message.success(`已发布 v${res.data.version_no}`);
      await loadDefinitions();
    }
  });
};

const showVersions = async record => {
  try {
    const res = await request.get(`/agent/definitions/${record.id}/versions`);
    if (res.code !== 200) throw new Error(res.message || '读取版本失败');
    versions.value = res.data?.items || [];
    versionVisible.value = true;
  } catch (error) {
    message.error(error.message || '读取版本失败');
  }
};

const removeDefinition = async record => {
  try {
    const res = await request.delete(`/agent/definitions/${record.id}`);
    if (res.code !== 200) throw new Error(res.message || '删除失败');
    message.success('已删除');
    if (selectedDefinition.value?.id === record.id) selectedDefinition.value = null;
    await loadDefinitions();
  } catch (error) {
    message.error(error.message || '删除失败');
  }
};

const loadSkillOptions = async () => {
  const res = await request.get('/agent/skills');
  if (res.code === 200) skillOptions.value = (res.data?.items || []).map(item => ({ name: item.name }));
};

const loadMcpNames = async () => {
  try {
    const res = await request.get('/agent/mcp');
    if (res.code === 200) mcpNames.value = Object.keys(res.data?.mcpServers || {});
  } catch (error) {
    mcpNames.value = [];
  }
};

// ---------------- 发现 ----------------
const findings = ref([]);
const findingTotal = ref(0);
const findingSummary = ref({});
const findingFilter = reactive({ status: 'open', severity: undefined, keyword: '', page: 1, size: 10 });
const findingColumns = [
  { title: '标题', dataIndex: 'title', key: 'title' },
  { title: '目标', dataIndex: 'target', key: 'target', width: 200 },
  { title: '级别', key: 'severity', width: 90 },
  { title: '状态', key: 'status', width: 160 },
  { title: '最近出现', dataIndex: 'last_seen_at', key: 'last_seen_at', width: 170 },
  { title: '操作', key: 'action', width: 80 }
];

const loadFindings = async () => {
  const params = { ...findingFilter };
  if (!params.severity) delete params.severity;
  const res = await request.get('/agent/findings', { params });
  if (res.code !== 200) throw new Error(res.message || '读取发现失败');
  findings.value = res.data?.items || [];
  findingTotal.value = res.data?.total || 0;
  findingFilter.page = res.data?.page || 1;
};

const loadFindingSummary = async () => {
  const res = await request.get('/agent/findings/summary');
  if (res.code === 200) findingSummary.value = res.data || {};
};

const changeFindingPage = page => {
  findingFilter.page = page;
  loadFindings().catch(error => message.error(error.message));
};

const reviewVisible = ref(false);
const reviewTarget = ref(null);
const reviewForm = reactive({ status: 'confirmed', reason: '' });

const openReview = record => {
  reviewTarget.value = record;
  reviewForm.status = 'confirmed';
  reviewForm.reason = '';
  reviewVisible.value = true;
};

const submitReview = async () => {
  saving.value = true;
  try {
    const res = await request.post(`/agent/findings/${reviewTarget.value.id}/review`, { ...reviewForm });
    if (res.code !== 200) throw new Error(res.message || '复核失败');
    message.success('复核已提交');
    reviewVisible.value = false;
    await Promise.all([loadFindings(), loadFindingSummary()]);
  } catch (error) {
    message.error(error.message || '复核失败');
  } finally {
    saving.value = false;
  }
};

// ---------------- 触发 ----------------
const triggers = ref([]);
const outbox = ref([]);
const triggerTaskTypes = ref([]);
const triggerDrawer = ref(false);
const triggerForm = reactive(emptyTrigger());
const triggerColumns = [
  { title: '规则', dataIndex: 'name', key: 'name', width: 180 },
  { title: '任务类型', key: 'types', width: 200 },
  { title: '状态', key: 'enabled', width: 90 },
  { title: '最近触发', dataIndex: 'last_run_at', key: 'last_run_at', width: 170 },
  { title: '操作', key: 'action', width: 200 }
];
const outboxColumns = [
  { title: '任务', dataIndex: 'ref_task_id', key: 'ref_task_id', width: 220 },
  { title: '状态', key: 'status', width: 100 },
  { title: '运行', dataIndex: 'run_id', key: 'run_id', width: 220 },
  { title: '时间', dataIndex: 'created_at', key: 'created_at', width: 170 },
  { title: '错误', key: 'error' }
];

function emptyTrigger() {
  return {
    id: '', name: '', definition_id: undefined, task_types: [],
    prompt_template: '', throttle_seconds: 0, max_runs_per_task: 1,
    notify: true, enabled: true
  };
}

const taskTypeLabel = value => triggerTaskTypes.value.find(item => item.value === value)?.label || value;
const outboxColor = value => ({ done: 'green', failed: 'red', skipped: 'default', running: 'blue' }[value] || 'default');

const loadTriggers = async () => {
  const res = await request.get('/agent/triggers');
  if (res.code !== 200) throw new Error(res.message || '读取触发规则失败');
  triggers.value = res.data?.items || [];
  triggerTaskTypes.value = res.data?.task_types || [];
};

const loadOutbox = async () => {
  const res = await request.get('/agent/triggers/outbox', { params: { limit: 30 } });
  if (res.code === 200) outbox.value = res.data?.items || [];
};

const openTrigger = record => {
  Object.assign(triggerForm, emptyTrigger());
  if (record) {
    Object.assign(triggerForm, {
      id: record.id,
      name: record.name,
      definition_id: record.definition_id || undefined,
      task_types: record.task_types || [],
      prompt_template: record.prompt_template,
      throttle_seconds: record.throttle_seconds,
      max_runs_per_task: record.max_runs_per_task,
      notify: record.notify,
      enabled: record.enabled
    });
  }
  triggerDrawer.value = true;
};

const saveTrigger = async () => {
  saving.value = true;
  try {
    const res = await request.post('/agent/triggers', { ...triggerForm });
    if (res.code !== 200) throw new Error(res.message || '保存失败');
    message.success('触发规则已保存');
    triggerDrawer.value = false;
    await loadTriggers();
  } catch (error) {
    message.error(error.message || '保存触发规则失败');
  } finally {
    saving.value = false;
  }
};

const removeTrigger = async record => {
  try {
    const res = await request.delete(`/agent/triggers/${record.id}`);
    if (res.code !== 200) throw new Error(res.message || '删除失败');
    message.success('已删除');
    await loadTriggers();
  } catch (error) {
    message.error(error.message || '删除失败');
  }
};

const manualVisible = ref(false);
const manualTarget = ref(null);
const manualTaskId = ref('');

const manualTrigger = record => {
  manualTarget.value = record;
  manualTaskId.value = '';
  manualVisible.value = true;
};

const submitManual = async () => {
  const taskId = manualTaskId.value.trim();
  if (!taskId) {
    message.warning('请填写任务 ID');
    return;
  }
  saving.value = true;
  try {
    const res = await request.post(`/agent/triggers/${manualTarget.value.id}/run`, { task_id: taskId });
    if (res.code !== 200) throw new Error(res.message || '触发失败');
    message.success('已提交，稍后可在触发记录中查看');
    manualVisible.value = false;
    await loadOutbox();
  } catch (error) {
    message.error(error.message || '触发失败');
  } finally {
    saving.value = false;
  }
};

// ---------------- 能力 ----------------
const capabilities = ref([]);
const capabilityColumns = [
  { title: '能力', dataIndex: 'key', key: 'key', width: 200 },
  { title: '名称', dataIndex: 'name', key: 'name', width: 180 },
  { title: '分组', key: 'group', width: 130 },
  { title: '来源', key: 'kind', width: 100 },
  { title: '风险', key: 'risk', width: 100 },
  { title: '启用', key: 'enabled', width: 70 },
  { title: '需授权', key: 'approval', width: 80 },
  { title: '说明', dataIndex: 'description', key: 'description' }
];

const loadCapabilities = async () => {
  const res = await request.get('/agent/capabilities');
  if (res.code !== 200) throw new Error(res.message || '读取能力失败');
  capabilities.value = res.data?.items || [];
  capabilityItems.value = capabilities.value;
  groups.value = res.data?.groups || [];
};

const toggleCapability = async (record, patch) => {
  try {
    const res = await request.post('/agent/capabilities', { key: record.key, ...patch });
    if (res.code !== 200) throw new Error(res.message || '更新失败');
    Object.assign(record, res.data);
  } catch (error) {
    message.error(error.message || '更新能力失败');
    await loadCapabilities();
  }
};

// ---------------- 授权 ----------------
const authorizations = ref([]);
const authMode = ref('manual');
const authModeSaving = ref(false);
const authorizationDrawer = ref(false);
const authorizationForm = reactive(emptyAuthorization());
const authorizationColumns = [
  { title: '授权', dataIndex: 'name', key: 'name', width: 180 },
  { title: '范围', key: 'targets' },
  { title: '时间窗', key: 'window', width: 200 },
  { title: '状态', key: 'status', width: 150 },
  { title: '操作', key: 'action', width: 170 }
];

function emptyAuthorization() {
  return {
    name: '', requester: '', window_start: '', window_end: '',
    domains: '', ips: '', cidrs: '', urls: '',
    capabilities: [], max_requests: 0, note: ''
  };
}

const authStatusColor = value => ({
  active: 'green', pending: 'orange', revoked: 'red', expired: 'default'
}[value] || 'default');

const targetsText = targets => {
  if (!targets) return '-';
  const parts = [];
  ['domains', 'ips', 'cidrs', 'urls'].forEach(key => {
    if (targets[key] && targets[key].length) parts.push(`${key === 'domains' ? '域名' : key === 'ips' ? 'IP' : key === 'cidrs' ? '网段' : 'URL'}：${targets[key].join('、')}`);
  });
  return parts.join('\n') || '-';
};

const splitLines = value => String(value || '')
  .split('\n')
  .map(item => item.trim())
  .filter(Boolean);

const loadAuthorizations = async () => {
  const res = await request.get('/agent/authorizations');
  if (res.code !== 200) throw new Error(res.message || '读取授权失败');
  authorizations.value = res.data?.items || [];
  authMode.value = res.data?.mode || 'manual';
};

const switchAuthMode = checked => {
  const next = checked ? 'full' : 'manual';
  if (next === 'full') {
    Modal.confirm({
      title: '开启全授权模式（Hack 模式）',
      content: '开启后智能体与工具库不再校验目标范围，任意目标都可被主动测试。请确认本次演练已获得完整授权，并自行承担风险。',
      okText: '确认开启',
      okType: 'danger',
      cancelText: '取消',
      onOk: async () => {
        await saveAuthMode('full');
      }
    });
    return;
  }
  saveAuthMode('manual');
};

const saveAuthMode = async mode => {
  authModeSaving.value = true;
  try {
    const res = await request.post('/agent/authorizations/mode', { mode });
    if (res.code !== 200) throw new Error(res.message || '切换失败');
    authMode.value = res.data?.mode || mode;
    message.success(`已切换为${res.data?.label || mode}`);
  } catch (error) {
    message.error(error.message || '切换授权模式失败');
    await loadAuthorizations();
  } finally {
    authModeSaving.value = false;
  }
};

const openAuthorization = () => {
  Object.assign(authorizationForm, emptyAuthorization());
  authorizationDrawer.value = true;
};

const saveAuthorization = async () => {
  saving.value = true;
  try {
    const payload = {
      name: authorizationForm.name,
      requester: authorizationForm.requester,
      window_start: authorizationForm.window_start,
      window_end: authorizationForm.window_end,
      capabilities: authorizationForm.capabilities,
      max_requests: authorizationForm.max_requests,
      note: authorizationForm.note,
      targets: {
        domains: splitLines(authorizationForm.domains),
        ips: splitLines(authorizationForm.ips),
        cidrs: splitLines(authorizationForm.cidrs),
        urls: splitLines(authorizationForm.urls)
      }
    };
    const res = await request.post('/agent/authorizations', payload);
    if (res.code !== 200) throw new Error(res.message || '提交失败');
    message.success('已提交，等待管理员审批');
    authorizationDrawer.value = false;
    await loadAuthorizations();
  } catch (error) {
    message.error(error.message || '提交授权失败');
  } finally {
    saving.value = false;
  }
};

const approveAuthorization = async record => {
  try {
    const res = await request.post(`/agent/authorizations/${record.id}/approve`, {});
    if (res.code !== 200) throw new Error(res.message || '审批失败');
    message.success('已生效');
    await loadAuthorizations();
  } catch (error) {
    message.error(error.message || '审批失败');
  }
};

const revokeAuthorization = record => {
  Modal.confirm({
    title: `撤销「${record.name}」`,
    content: '撤销后受控探测会立即失效，确认继续？',
    okText: '撤销',
    okType: 'danger',
    cancelText: '取消',
    onOk: async () => {
      const res = await request.post(`/agent/authorizations/${record.id}/revoke`, { reason: '管理员撤销' });
      if (res.code !== 200) throw new Error(res.message || '撤销失败');
      message.success('已撤销');
      await loadAuthorizations();
    }
  });
};

const removeAuthorization = async record => {
  try {
    const res = await request.delete(`/agent/authorizations/${record.id}`);
    if (res.code !== 200) throw new Error(res.message || '删除失败');
    message.success('已删除');
    await loadAuthorizations();
  } catch (error) {
    message.error(error.message || '删除失败');
  }
};

// ---------------- 用量 ----------------
const usage = ref({});
const usageDays = ref(7);
const usageColumns = [
  { title: '日期', dataIndex: 'day', key: 'day', width: 140 },
  { title: '运行次数', dataIndex: 'runs', key: 'runs', width: 110 },
  { title: '总 token', dataIndex: 'total_tokens', key: 'total_tokens', width: 130 },
  { title: '费用（元）', dataIndex: 'cost', key: 'cost', width: 120 }
];

const loadUsage = async () => {
  const res = await request.get('/agent/usage/summary', { params: { days: usageDays.value } });
  if (res.code === 200) usage.value = res.data || {};
};

// ---------------- 加载与切换 ----------------
const LOADERS = {
  definitions: async () => { await loadDefinitions(); },
  findings: async () => { await Promise.all([loadFindings(), loadFindingSummary()]); },
  triggers: async () => { await Promise.all([loadTriggers(), loadOutbox()]); },
  capabilities: loadCapabilities,
  authorizations: loadAuthorizations,
  usage: loadUsage
};

const onTabChange = async key => {
  loading.value = true;
  try {
    await LOADERS[key]?.();
  } catch (error) {
    message.error(error.message || '加载数据失败');
  } finally {
    loading.value = false;
  }
};

const refreshAll = async () => {
  loading.value = true;
  try {
    await onTabChange(activeTab.value);
  } finally {
    loading.value = false;
  }
};

onMounted(async () => {
  await Promise.allSettled([loadSkillOptions(), loadCapabilities(), loadMcpNames()]);
  await onTabChange(activeTab.value);
});
</script>

<style scoped>
.manage-page { padding: 20px 24px 40px; }
.manage-heading { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; margin-bottom: 8px; }
.manage-heading h1 { margin: 0 0 6px; font-size: 22px; color: var(--xx-text); }
.manage-heading p { margin: 0; color: var(--xx-text-muted); line-height: 1.7; }
.toolbar { display: flex; justify-content: space-between; align-items: center; gap: 12px; margin: 4px 0 14px; flex-wrap: wrap; }
.hint { color: var(--xx-text-muted); font-size: 12.5px; line-height: 1.6; }
.stat-row { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; margin-bottom: 14px; }
.stat-card { display: flex; flex-direction: column; gap: 4px; padding: 14px 16px; border: 1px solid var(--xx-border); border-radius: 8px; background: #fafafa; }
.stat-card span { color: var(--xx-text-muted); font-size: 12.5px; }
.stat-card strong { font-size: 20px; color: var(--xx-text); }
.mode-card {
  display: flex; justify-content: space-between; align-items: center; gap: 16px;
  padding: 14px 16px; margin-bottom: 14px; border-radius: 8px;
  border: 1px solid #fecaca; background: #fef2f2;
}
.mode-card strong { color: #b91c1c; }
.mode-card p { margin: 4px 0 0; }
.review-box { padding: 12px; margin-bottom: 14px; border: 1px solid var(--xx-border); border-radius: 8px; background: #fafafa; }
.review-box p { margin: 0 0 6px; }
.drawer-footer { display: flex; justify-content: flex-end; gap: 10px; margin-top: 8px; }
:deep(.row-active) { background: #f0fdfa; }
</style>
