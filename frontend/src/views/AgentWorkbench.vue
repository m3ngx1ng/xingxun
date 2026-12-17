<template>
  <div class="agent-page">
    <header class="agent-heading">
      <div>
        <h1>Agent 指挥台</h1>
        <p>查询平台数据、下发任务与资产分组、编排计划任务；写操作会先生成待确认动作，由你确认后执行。</p>
      </div>
      <div class="head-actions">
        <a-tag :color="configReady ? 'green' : 'orange'">
          {{ configReady ? '模型：' + config.model : '未配置模型' }}
        </a-tag>
        <a-button @click="openConfig">模型设置</a-button>
        <a-button @click="openAssets">智能体配置</a-button>
        <a-button :disabled="!activeConversationId" @click="openWorkspace">工作空间</a-button>
        <a-button type="primary" @click="newConversation">新建会话</a-button>
      </div>
    </header>

    <a-alert v-if="!configReady" type="warning" show-icon class="config-tip"
      message="尚未配置模型，对话不可用"
      description="点击右上角「模型设置」，填写任意 OpenAI 兼容接口的地址、密钥与模型名称。" />

    <div class="agent-body">
      <aside class="conv-list">
        <div v-for="item in conversations" :key="item.id"
          :class="['conv-item', { active: item.id === activeConversationId }]"
          @click="selectConversation(item.id)">
          <div class="conv-title">{{ item.title || '未命名会话' }}</div>
          <div class="conv-time">{{ item.updated_at }}</div>
          <button class="conv-del" title="删除会话" @click.stop="removeConversation(item)">×</button>
        </div>
        <div v-if="!conversations.length" class="conv-empty">暂无会话</div>
      </aside>

      <section class="chat">
        <div ref="scrollRef" class="chat-scroll" @scroll="handleScroll">
          <div v-if="!messages.length && !currentRun" class="chat-empty">
            <p>向智能体提一个关于平台数据的问题，例如：</p>
            <a-tag v-for="sample in samples" :key="sample" class="sample" @click="useSample(sample)">{{ sample }}</a-tag>
          </div>

          <template v-for="(item, index) in messages" :key="index">
            <!-- 动作处理结果由平台写入 system 消息，作为居中提示展示。 -->
            <div v-if="item.role === 'system'" class="system-notice">
              <div class="system-notice-text">{{ item.content }}</div>
            </div>
            <template v-else>
              <div :class="['bubble', item.role]">
                <div class="bubble-role">{{ item.role === 'user' ? '我' : '智能体' }}</div>
                <div v-if="item.role === 'user'" class="bubble-text">{{ item.content }}</div>
                <div v-else class="bubble-text markdown" v-html="renderMarkdown(item.content)"></div>
              </div>

              <!-- 01：过程面板紧跟本轮提问之后，结论回复自然落在过程下方；自动续跑时放到底部。 -->
              <div v-if="showRunPanel && !isContinuation && index === lastUserIndex" class="run-panel">
                <div class="run-head">
                  <a-spin v-if="isRunning" size="small" />
                  <span class="run-title">{{ runTitle }}</span>
                  <a-button v-if="isRunning" size="small" danger ghost @click="stopRun">停止</a-button>
                </div>
                <div v-if="steps.length" class="steps">
                  <div v-for="(step, stepIndex) in steps" :key="stepIndex" :class="['step', step.kind]">
                    <template v-if="step.kind === 'tool'">
                      <div class="step-title">
                        <ApiOutlined />
                        <span class="tool-name">{{ step.name }}</span>
                        <a-tag v-if="step.error" color="red">失败</a-tag>
                        <a-tag v-else-if="step.done" color="green">完成</a-tag>
                        <a-tag v-else>执行中</a-tag>
                      </div>
                      <pre class="step-args">{{ step.args }}</pre>
                      <pre v-if="step.result" class="step-result">{{ step.result }}</pre>
                    </template>
                    <template v-else>
                      <div :class="['step-note', { error: step.error }]">{{ step.text }}</div>
                    </template>
                  </div>
                </div>
              </div>
            </template>
          </template>

          <!-- 02：没有提问（例如直接运行或动作确认后的自动续跑）时，过程面板单独展示在末尾。 -->
          <div v-if="showRunPanel && (lastUserIndex < 0 || isContinuation)" class="run-panel">
            <div class="run-head">
              <a-spin v-if="isRunning" size="small" />
              <span class="run-title">{{ runTitle }}</span>
              <a-button v-if="isRunning" size="small" danger ghost @click="stopRun">停止</a-button>
            </div>
            <div v-if="steps.length" class="steps">
              <div v-for="(step, stepIndex) in steps" :key="stepIndex" :class="['step', step.kind]">
                <template v-if="step.kind === 'tool'">
                  <div class="step-title">
                    <ApiOutlined />
                    <span class="tool-name">{{ step.name }}</span>
                    <a-tag v-if="step.error" color="red">失败</a-tag>
                    <a-tag v-else-if="step.done" color="green">完成</a-tag>
                    <a-tag v-else>执行中</a-tag>
                  </div>
                  <pre class="step-args">{{ step.args }}</pre>
                  <pre v-if="step.result" class="step-result">{{ step.result }}</pre>
                </template>
                <template v-else>
                  <div :class="['step-note', { error: step.error }]">{{ step.text }}</div>
                </template>
              </div>
            </div>
          </div>
        </div>

        <div class="composer-area">
          <!-- 用户向上翻阅历史时不再强制跟随，点击按钮回到最新输出 -->
          <button v-if="!following && (messages.length || showRunPanel)" class="back-latest" type="button" @click="backToLatest">
            <span class="back-latest-arrow">↓</span>{{ isRunning ? '回到最新输出' : '回到最新位置' }}
          </button>
          <!-- 待确认动作：模型只能生成动作，确认后才真正下发到平台 -->
          <div v-if="pendingActions.length" class="action-panel">
            <div class="action-head">
              <span class="action-title">待确认动作（{{ pendingActions.length }}）</span>
              <span class="action-hint">确认后才会真正下发到平台</span>
            </div>
            <div v-for="item in pendingActions" :key="item.id" class="action-card">
              <div class="action-main">
                <a-tag color="blue">{{ item.action_label }}</a-tag>
                <span class="action-summary">{{ item.summary }}</span>
              </div>
              <div v-if="item.status === 'failed' && item.error" class="action-error">
                执行失败：{{ item.error }}
              </div>
              <div class="action-btns">
                <a-button size="small" type="primary" :loading="actionBusy === item.id"
                  @click="confirmAction(item)">确认执行</a-button>
                <a-button size="small" :disabled="actionBusy === item.id"
                  @click="cancelAction(item)">取消</a-button>
              </div>
            </div>
          </div>
          <div v-if="quickPrompts.length || skillOptions.length || definitionOptions.length" class="quick-row">
            <span class="quick-label">快速开始</span>
            <a-select v-if="definitionOptions.length" v-model:value="definitionId" size="small"
              class="skill-select" placeholder="智能体定义" allow-clear
              :options="definitionOptions" />
            <a-select v-if="skillOptions.length" v-model:value="forcedSkill" size="small"
              class="skill-select" placeholder="指定技能" allow-clear
              :options="skillOptions" @change="applySkill" />
            <a-tag v-for="item in quickPrompts" :key="item.id" class="quick"
              :title="item.description || ''" @click="useQuick(item)">{{ item.name }}</a-tag>
          </div>
          <div class="composer">
            <!-- 斜杠命令提示：输入 / 弹出可选命令，支持方向键与回车选择 -->
            <div v-if="showSlash" class="slash-menu">
              <div class="slash-head">斜杠命令与技能（↑↓ 选择，Enter 确认，Esc 关闭）</div>
              <div v-for="(item, itemIndex) in slashCommands" :key="item.key"
                :class="['slash-item', { active: itemIndex === slashIndex }]"
                @mousedown.prevent="selectSlash(item)"
                @mouseenter="slashIndex = itemIndex">
                <span class="slash-command">{{ item.command }}</span>
                <span class="slash-kind">{{ item.kind }}</span>
                <span class="slash-desc">{{ item.description }}</span>
              </div>
            </div>
            <a-textarea v-model:value="draft" :auto-size="{ minRows: 2, maxRows: 6 }"
              placeholder="输入问题，Enter 发送，Shift+Enter 换行；输入 / 查看命令与技能；分析进行中按 Enter 可插队发送" :disabled="sending"
              @pressEnter="handleEnter" @keydown="handleKeydown" />
            <a-tooltip :title="isRunning ? '暂停对话' : '发送'">
              <a-button type="primary" shape="circle" :danger="isRunning"
                :loading="isRunning ? stopping : sending"
                :disabled="!isRunning && (!draft.trim() || !configReady)"
                @click="isRunning ? stopRun() : send()">
                <template #icon>
                  <PauseOutlined v-if="isRunning" />
                  <SendOutlined v-else />
                </template>
              </a-button>
            </a-tooltip>
          </div>
        </div>
      </section>
    </div>

    <a-modal v-model:visible="configVisible" title="模型设置" :confirm-loading="savingConfig"
      ok-text="保存" cancel-text="取消" :width="680" @ok="saveConfig">
      <a-form layout="vertical">
        <a-form-item label="接口地址" extra="任意 OpenAI 兼容地址，以 /v1 结尾，例如 https://api.openai.com/v1">
          <a-input v-model:value="config.base_url" placeholder="https://api.openai.com/v1" />
        </a-form-item>
        <a-form-item label="密钥" extra="保存后不再返回明文；显示为 ******** 表示沿用已保存的密钥。">
          <a-input-password v-model:value="config.api_key" autocomplete="new-password" placeholder="sk-..." />
        </a-form-item>
        <a-form-item label="模型名称">
          <div class="model-row">
            <a-auto-complete v-model:value="config.model" :options="modelOptions" style="flex: 1"
              placeholder="点击右侧按钮拉取，或手动填写" />
            <a-button :loading="loadingModels" @click="fetchModels">拉取模型列表</a-button>
          </div>
        </a-form-item>
        <a-row :gutter="[12, 0]">
          <a-col :xs="24" :md="8">
            <a-form-item label="温度">
              <a-input-number v-model:value="config.temperature" :min="0" :max="2" :step="0.1" style="width: 100%" />
            </a-form-item>
          </a-col>
          <a-col :xs="24" :md="8">
            <a-form-item label="最大上下文长度" extra="按所用模型填写，如 128K 填 128000">
              <a-input-number v-model:value="config.context_limit" :min="4000" :max="2000000" :step="1000" style="width: 100%" />
            </a-form-item>
          </a-col>
          <a-col :xs="24" :md="8">
            <a-form-item label="最大输出 token" extra="单次回复的上限，如 16K 填 16384">
              <a-input-number v-model:value="config.max_output_tokens" :min="256" :max="131072" :step="1024" style="width: 100%" />
            </a-form-item>
          </a-col>
        </a-row>
        <a-form-item label="请求超时（秒）">
          <a-input-number v-model:value="config.timeout" :min="5" :max="300" style="width: 160px" />
        </a-form-item>
        <a-divider style="margin: 4px 0 14px">长期规则</a-divider>
        <a-form-item label="用户长期规则"
          extra="对所有会话生效，优先级高于默认工作方式；例如：报告一律用中文、高危发现必须附复现步骤与证据。">
          <a-textarea v-model:value="config.rules" :auto-size="{ minRows: 3, maxRows: 8 }"
            :maxlength="4000" show-count placeholder="留空表示不启用长期规则" />
        </a-form-item>
        <a-divider style="margin: 4px 0 14px">用量预算</a-divider>
        <a-row :gutter="[12, 0]">
          <a-col :xs="24" :md="8">
            <a-form-item label="每日 token 上限" extra="0 表示不限制">
              <a-input-number v-model:value="config.daily_token_limit" :min="0" :max="1000000000" :step="100000" style="width: 100%" />
            </a-form-item>
          </a-col>
          <a-col :xs="12" :md="8">
            <a-form-item label="输入单价（元/千 token）">
              <a-input-number v-model:value="config.price_in" :min="0" :step="0.001" style="width: 100%" />
            </a-form-item>
          </a-col>
          <a-col :xs="12" :md="8">
            <a-form-item label="输出单价（元/千 token）">
              <a-input-number v-model:value="config.price_out" :min="0" :step="0.001" style="width: 100%" />
            </a-form-item>
          </a-col>
        </a-row>
        <a-form-item label="主动执行需授权"
          extra="关闭时工具库与受控探测可直接对目标执行；开启后目标必须命中「智能体运营 → 授权范围」中生效的授权。">
          <a-switch v-model:checked="config.require_authorization" />
        </a-form-item>
      </a-form>
    </a-modal>

    <a-drawer v-model:visible="assetsVisible" title="智能体配置" placement="right" :width="780">
      <a-tabs v-model:activeKey="assetsTab">
        <a-tab-pane key="system" tab="提示词">
          <div class="asset-status">
            <a-tag :color="config.system_prompt ? 'blue' : 'green'">
              {{ config.system_prompt ? '当前生效：自定义提示词' : '当前生效：' + currentPresetLabel }}
            </a-tag>
            <span class="status-note">自定义正文会替换内置提示词；技能索引与当前时间由系统自动追加，无需手写。</span>
          </div>
          <a-form layout="vertical" style="margin-bottom: 6px;">
            <a-form-item label="内置提示词模板"
              extra="「渗透测试」按信息收集 → 探测 → 验证 → 取证 → 报告推进，适合主动测试；自定义正文非空时以自定义为准。">
              <a-radio-group v-model:value="config.prompt_mode" button-style="solid">
                <a-radio-button v-for="item in promptPresets" :key="item.value" :value="item.value">
                  {{ item.label }}
                </a-radio-button>
              </a-radio-group>
            </a-form-item>
          </a-form>
          <a-textarea v-model:value="promptDraft" class="code-editor"
            :auto-size="{ minRows: 12, maxRows: 24 }" spellcheck="false"
            placeholder="留空表示使用内置提示词；可先点「填入内置正文」再修改" />
          <div class="asset-actions">
            <a-button type="primary" size="small" :loading="savingPrompt" @click="saveSystemPrompt">保存提示词</a-button>
            <a-button size="small" @click="promptDraft = config.system_prompt_default || ''">填入内置正文</a-button>
            <a-button size="small" @click="promptDraft = ''">清空（使用内置）</a-button>
          </div>
          <a-divider orientation="left" class="builtin-divider">内置提示词（只读）</a-divider>
          <pre class="builtin-view">{{ config.system_prompt_default || '' }}</pre>
        </a-tab-pane>

        <a-tab-pane v-for="kind in assetKinds" :key="kind.key" :tab="kind.label">
          <p class="asset-tip">{{ kind.tip }}</p>
          <div class="asset-actions">
            <a-button type="primary" size="small" @click="startCreate(kind.key)">新增{{ kind.label }}</a-button>
            <a-button size="small" :loading="assets[kind.key].loading" @click="loadAssets(kind.key)">刷新</a-button>
            <a-upload v-if="kind.key === 'skill'" :show-upload-list="false" accept=".md,.zip"
              :before-upload="uploadSkill">
              <a-button size="small" :loading="importing">上传技能包</a-button>
            </a-upload>
            <span v-if="kind.key === 'skill'" class="status-note">
              .md 单文件，或含 SKILL.md 的 .zip 包（scripts/references 等作为附属文件保存）
            </span>
          </div>

          <div class="asset-list">
            <div v-for="item in assets[kind.key].items" :key="item.id" class="asset-item">
              <div class="asset-main">
                <div class="asset-name">
                  {{ item.name }}
                  <a-tag :color="item.builtin ? 'blue' : 'green'" class="tiny-tag">{{ item.builtin ? '内置' : '自定义' }}</a-tag>
                  <a-tag v-if="!item.enabled" class="tiny-tag">已停用</a-tag>
                </div>
                <div class="asset-desc">
                  {{ item.description || '无描述' }}
                  <span v-if="item.file_count" class="file-badge">· {{ item.file_count }} 个附属文件</span>
                </div>
              </div>
              <a-switch size="small" :checked="item.enabled"
                @change="(checked) => toggleAsset(kind.key, item, checked)" />
              <a-button type="link" size="small" @click="viewAsset(item)">查看</a-button>
              <a-button type="link" size="small" @click="editAsset(kind.key, item)">编辑</a-button>
              <a-popconfirm title="删除后不可恢复，确认删除？" ok-text="删除" cancel-text="取消"
                @confirm="removeAsset(kind.key, item)">
                <a-button type="link" size="small" danger>删除</a-button>
              </a-popconfirm>
            </div>
            <div v-if="!assets[kind.key].items.length" class="asset-empty">暂无{{ kind.label }}</div>
          </div>

          <a-form layout="vertical" class="asset-form">
            <a-form-item :label="assets[kind.key].form.id ? '编辑「' + assets[kind.key].form.name + '」' : '新增' + kind.label">
              <a-input v-model:value="assets[kind.key].form.name"
                :maxlength="kind.key === 'skill' ? 64 : 32"
                :placeholder="kind.key === 'skill' ? '小写字母、数字与连字符，如 vuln-triage' : '名称，中文、字母、数字、下划线或短横线'" />
            </a-form-item>
            <a-form-item label="描述">
              <a-input v-model:value="assets[kind.key].form.description"
                :maxlength="kind.key === 'skill' ? 1024 : 300"
                :placeholder="kind.key === 'skill' ? '必填：说明做什么 + 何时使用，模型据此判断是否加载' : '一句话说明这条指令的用途'" />
            </a-form-item>
            <a-form-item label="正文">
              <a-textarea v-model:value="assets[kind.key].form.content" :auto-size="{ minRows: 6, maxRows: 18 }"
                :placeholder="kind.key === 'skill' ? '写给模型执行的分析步骤与红线，支持 Markdown' : '提交给智能体的完整提问模板'" />
            </a-form-item>
            <a-form-item label="启用">
              <a-switch v-model:checked="assets[kind.key].form.enabled" />
            </a-form-item>
            <div class="asset-actions">
              <a-button type="primary" size="small" :loading="assets[kind.key].saving" @click="saveAsset(kind.key)">保存</a-button>
              <a-button size="small" @click="resetForm(kind.key)">清空表单</a-button>
            </div>
          </a-form>
        </a-tab-pane>

        <a-tab-pane key="mcp" tab="MCP">
          <div class="mcp-guide">
            <div class="mcp-guide-title">配置说明</div>
            <ul class="mcp-guide-list">
              <li><b>可同时配置多个服务</b>：在 <code>mcpServers</code> 里可以写多个服务，最多 20 个。对象键名就是服务名，只允许 1–32 位字母、数字、下划线或短横线；<code>my-server</code> 与 <code>my_server</code> 会被视为同一个服务，不能同时存在。</li>
              <li><b>两种连接方式二选一，不能同时填 command 和 url</b>：
                <ul>
                  <li><b>stdio（本地进程）</b>：填 <code>command</code> 和 <code>args</code>，可选 <code>env</code>、<code>cwd</code>。command 只能是单个可执行文件，不能带空格和参数，参数放进 args。</li>
                  <li><b>Streamable HTTP（远程服务）</b>：填 <code>url</code> 和可选 <code>headers</code>。url 必须是 HTTP(S) 地址，不能包含账号密码、查询参数（?xxx）或锚点（#xxx）。</li>
                </ul>
                不填 <code>type</code> 会根据 command/url 自动识别；<code>type</code> 只支持 stdio 与 http/streamable-http，<b>不支持旧版 SSE</b>。
              </li>
              <li><b>通用字段</b>：<code>enabled</code> 为 false 时暂停该服务（默认 true）；<code>timeout</code> 为单次请求超时秒数，范围 1–300，默认 60；<code>description</code> 为可选说明，最多 300 字。</li>
              <li><b>凭证保存规则</b>：<code>env</code> 与 <code>headers</code> 中键名包含 token、key、secret、authorization、password、cookie 的值，保存后再读取会显示为 <code>********</code>。保持星号不变再次保存会沿用原值；把值改成空字符串并保存即清空该项。</li>
              <li><b>使用效果</b>：保存后从下一次提问或新会话开始生效，MCP 工具在对话中显示为 <code>mcp__服务名__工具名</code>。可在「智能体运营 → 定义 → 外部 MCP 工具」限定某个 Agent 只能用其中几个服务；也可在「能力」里按 <code>mcp:服务名</code> 单独启用或停用。</li>
            </ul>
            <details class="mcp-example-box">
              <summary>查看配置示例（stdio 与 Streamable HTTP 混合）</summary>
              <pre class="mcp-example">{
  "mcpServers": {
    "github": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-github"],
      "env": { "GITHUB_PERSONAL_ACCESS_TOKEN": "xxx" },
      "description": "GitHub 仓库与 Issue 查询",
      "timeout": 60
    },
    "internal-api": {
      "url": "https://mcp.example.com/mcp",
      "headers": { "Authorization": "Bearer xxx" },
      "description": "内部资产查询服务"
    },
    "disabled-demo": {
      "command": "python",
      "args": ["server.py"],
      "enabled": false
    }
  }
}</pre>
            </details>
            <p class="asset-tip mcp-op-tip">
              填写完成后点击「保存配置」才会生效；右侧下拉框用于选择具体服务，再点击「测试连接」或「删除服务」（删除只移除所选服务，不影响其它服务）。
            </p>
          </div>
          <a-textarea v-model:value="mcpText" class="code-editor"
            :auto-size="{ minRows: 14, maxRows: 24 }" spellcheck="false" />
          <div class="asset-actions">
            <a-button type="primary" size="small" :loading="savingMcp" @click="saveMcp">保存配置</a-button>
            <a-button size="small" @click="loadMcp">重新读取</a-button>
            <a-select v-model:value="mcpTestName" size="small" style="width: 170px"
              placeholder="选择服务" :options="mcpNameOptions" />
            <a-button size="small" :loading="testingMcp" @click="testMcp">测试连接</a-button>
            <a-popconfirm title="确定删除所选 MCP 服务吗？" ok-text="删除" cancel-text="取消" @confirm="deleteMcp">
              <a-button size="small" danger :disabled="!mcpNameOptions.length">删除服务</a-button>
            </a-popconfirm>
          </div>
          <div v-if="mcpTestResult" :class="['mcp-result', { error: !mcpTestResult.ok }]">
            <div>{{ mcpTestResult.ok ? '连接成功，发现 ' + mcpTestResult.tools.length + ' 个工具' : '连接失败：' + mcpTestResult.error }}</div>
            <div v-for="tool in mcpTestResult.tools" :key="tool.name" class="mcp-tool">
              {{ tool.name }} — {{ tool.description || '无描述' }}
            </div>
          </div>
        </a-tab-pane>
      </a-tabs>
    </a-drawer>

    <a-modal v-model:visible="viewVisible" :footer="null" :title="viewTitle" :width="700">
      <div class="asset-status">
        <a-tag :color="viewItem.builtin ? 'blue' : 'green'">{{ viewItem.builtin ? '内置' : '自定义' }}</a-tag>
        <a-tag v-if="!viewItem.enabled" class="tiny-tag">已停用</a-tag>
        <span class="status-note">{{ viewItem.description || '无描述' }}</span>
      </div>
      <pre class="builtin-view">{{ viewItem.content }}</pre>
      <template v-if="viewItem.files && viewItem.files.length">
        <div class="asset-status view-files-head">附属文件（{{ viewItem.files.length }}）</div>
        <div class="file-list">
          <a v-for="file in viewItem.files" :key="file.path" class="file-item"
            :href="downloadUrl(viewItem.id, file.path)" target="_blank" rel="noopener">
            <span class="file-path">{{ file.path }}</span>
            <span class="file-size">{{ file.size }} 字节</span>
          </a>
        </div>
      </template>
    </a-modal>

    <a-drawer v-model:open="workspaceVisible" title="工作空间" placement="right" :width="640">
      <div class="ws-toolbar">
        <a-upload :show-upload-list="false" :before-upload="uploadWorkspaceFile" :disabled="!activeConversationId">
          <a-button type="primary" :loading="wsUploading" :disabled="!activeConversationId">上传文件</a-button>
        </a-upload>
        <a-button @click="loadWorkspace" :loading="wsLoading">刷新</a-button>
        <span class="hint">单文件 ≤ {{ wsLimits.max_file_mb || 20 }} MB</span>
      </div>
      <p class="ws-note">
        这是一个真实目录：智能体可以在里面写脚本并用命令执行、安装依赖，扫描输出与报告也会保存到这里；
        你也可以上传目标清单让它直接读取，或下载结果。
      </p>
      <a-table :columns="wsColumns" :data-source="wsFiles" row-key="path" size="small"
        :pagination="false" :loading="wsLoading">
        <template #bodyCell="{ column, record }">
          <template v-if="column.key === 'size'">{{ formatSize(record.size) }}</template>
          <template v-else-if="column.key === 'source'">
            <a-tag :color="record.source === 'user' ? 'blue' : 'green'">
              {{ record.source === 'user' ? '我上传' : '智能体' }}
            </a-tag>
          </template>
          <template v-else-if="column.key === 'action'">
            <a-space>
              <a @click="downloadWorkspaceFile(record)">下载</a>
              <a-popconfirm title="删除该文件？" ok-text="删除" cancel-text="取消" @confirm="deleteWorkspaceFile(record)">
                <a style="color:#d4380d">删除</a>
              </a-popconfirm>
            </a-space>
          </template>
        </template>
      </a-table>
      <a-empty v-if="!wsFiles.length && !wsLoading" description="工作空间为空" />
    </a-drawer>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, nextTick, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { message, Modal } from 'ant-design-vue';
import { ApiOutlined, PauseOutlined, SendOutlined } from '@ant-design/icons-vue';
import request from '@/utils/request';
import { renderMarkdown } from '@/utils/markdown';

const POLL_INTERVAL = 800;
const MAX_POLL_TIMES = 1200;
// 记住当前会话与未结束的运行，离开页面再回来时恢复现场。
const CONVERSATION_KEY = 'xingxun_agent_conversation';
const RUN_KEY = 'xingxun_agent_run';

const route = useRoute();
const router = useRouter();

const samples = [
  '最近有哪些任务发现了高危漏洞？',
  '列一下当前资产组和资产数量',
  '某个任务的结果里有哪些可疑站点？'
];

const conversations = ref([]);
const activeConversationId = ref('');
const messages = ref([]);
const draft = ref('');
const sending = ref(false);
const stopping = ref(false);
// 页面是否仍在显示，离开后异步回调不再启动轮询，只保留待恢复现场。
let alive = true;

const currentRun = ref(null);
const currentRunId = ref('');
const lastUserIndex = computed(() => {
  for (let i = messages.value.length - 1; i >= 0; i -= 1) {
    if (messages.value[i].role === 'user') return i;
  }
  return -1;
});
const isContinuation = computed(() => Boolean(currentRun.value?.continuation));
const showRunPanel = computed(() => Boolean(currentRun.value) || runEvents.value.length > 0);
const runEvents = ref([]);
const pollTimer = ref(null);
const pollCount = ref(0);

const configVisible = ref(false);
const savingConfig = ref(false);
const loadingModels = ref(false);
const modelList = ref([]);
const config = ref({
  base_url: 'https://api.openai.com/v1',
  api_key: '',
  model: '',
  temperature: 0.2,
  context_limit: 128000,
  max_output_tokens: 16384,
  timeout: 60,
  daily_token_limit: 0,
  price_in: 0,
  price_out: 0,
  require_authorization: false,
  rules: ''
});
const configReady = ref(false);
const scrollRef = ref(null);
// 是否跟随最新输出：用户向上翻阅历史时暂停自动滚动，避免被强制拉回底部。
const following = ref(true);

// 智能体配置抽屉：提示词、技能、快捷指令、外部 MCP 服务
const assetsVisible = ref(false);
const assetsTab = ref('system');
const promptDraft = ref('');
// 内置提示词模板：标准分析 / 渗透测试，二选一生效。
const promptPresets = ref([]);
const currentPresetLabel = computed(() => {
  const item = promptPresets.value.find(entry => entry.value === config.value.prompt_mode);
  return item ? item.label : '内置提示词';
});
const savingPrompt = ref(false);

// 切换内置模板时同步刷新下面「只读预览」与「填入内置正文」的正文。
watch(() => config.value.prompt_mode, (mode) => { loadBuiltinPrompt(mode); });

const loadBuiltinPrompt = async (mode) => {
  try {
    const res = await request.get('/agent/prompts/builtin', {
      params: { mode: mode || 'standard' }
    });
    if (res.code === 200) config.value.system_prompt_default = res.data.content || '';
  } catch (error) {
    // 读取失败保留上一次预览，不影响已保存配置。
  }
};
const assets = reactive({
  skill: {
    items: [], loading: false, saving: false,
    form: { id: '', name: '', description: '', content: '', enabled: true }
  },
  prompt: {
    items: [], loading: false, saving: false,
    form: { id: '', name: '', description: '', content: '', enabled: true }
  }
});
const assetKinds = [
  {
    key: 'skill',
    label: '技能',
    tip: '技能由「名称 + 描述 + 正文」组成：名称用小写字母、数字与连字符，描述必填且要写清何时使用；系统提示词只放索引，模型相关时再读取正文执行。'
  },
  {
    key: 'prompt',
    label: '快捷指令',
    tip: '快捷指令显示在输入框上方，点击即可填入提问模板，可自行修改后再发送。'
  }
];
const quickPrompts = computed(() => assets.prompt.items.filter((item) => item.enabled));
const skillOptions = computed(() => assets.skill.items
  .filter((item) => item.enabled)
  .map((item) => ({ value: item.name, label: item.name })));
const forcedSkill = ref(undefined);
// 智能体定义：选中后按该定义的发布快照执行，留空使用平台内置配置。
const definitionId = ref(undefined);
const definitionOptions = ref([]);

const loadDefinitions = async () => {
  try {
    const res = await request.get('/agent/definitions');
    if (res.code !== 200) throw new Error(res.message || '读取定义失败');
    definitionOptions.value = (res.data?.items || []).map(item => ({
      value: item.id,
      label: item.published_version ? `${item.name} v${item.published_version}` : `${item.name}（未发布）`
    }));
  } catch (error) {
    definitionOptions.value = [];
  }
};

const importing = ref(false);
const viewVisible = ref(false);
const viewItem = ref({ id: '', name: '', description: '', content: '', builtin: false, enabled: true, files: [] });
const viewTitle = computed(() => (viewItem.value.builtin ? '内置' : '自定义') + '：' + (viewItem.value.name || ''));

const mcpText = ref('');
const savingMcp = ref(false);
const mcpTestName = ref('');
const testingMcp = ref(false);
const mcpTestResult = ref(null);

const parseMcp = () => {
  try {
    const data = JSON.parse(mcpText.value || '{}');
    const servers = data && data.mcpServers;
    if (!servers || typeof servers !== 'object' || Array.isArray(servers)) return null;
    return servers;
  } catch (error) {
    return null;
  }
};

const mcpNameOptions = computed(() => {
  const servers = parseMcp();
  return servers ? Object.keys(servers).map((name) => ({ value: name, label: name })) : [];
});

const modelOptions = computed(() => modelList.value.map((name) => ({ value: name })));

const isRunning = computed(() => {
  const status = currentRun.value?.status || '';
  return status === 'pending' || status === 'running';
});

const runTitle = computed(() => {
  const status = currentRun.value?.status || '';
  const map = { pending: '排队中', running: '分析中', done: '分析完成', error: '分析失败', stopped: '已停止' };
  return map[status] || '准备中';
});

const steps = computed(() => {
  const list = [];
  let open = null;
  for (const event of runEvents.value) {
    const payload = event.payload || {};
    if (event.type === 'tool_start') {
      open = { kind: 'tool', name: payload.name || '', args: payload.arguments || '', result: '', error: false, done: false };
      list.push(open);
    } else if (event.type === 'tool_end') {
      const target = open || list[list.length - 1];
      if (target && target.kind === 'tool') {
        target.result = payload.result || '';
        target.error = !!payload.is_error;
        target.done = true;
      }
      open = null;
    } else if (event.type === 'status' || event.type === 'error') {
      list.push({ kind: 'note', text: payload.text || '', error: event.type === 'error' });
    }
  }
  return list;
});

const handleScroll = () => {
  const node = scrollRef.value;
  if (!node) return;
  const distance = node.scrollHeight - node.scrollTop - node.clientHeight;
  following.value = distance <= 80;
};

const scrollToBottom = async (force = false) => {
  if (!force && !following.value) return;
  await nextTick();
  const node = scrollRef.value;
  if (!node) return;
  node.scrollTop = node.scrollHeight;
  following.value = true;
};

const backToLatest = () => {
  following.value = true;
  scrollToBottom(true);
};

const loadConfig = async () => {
  try {
    const res = await request.get('/api/agent/config');
    if (res.code !== 200 || !res.data) return;
    config.value = { ...config.value, ...res.data, api_key: res.data.api_key || '' };
    configReady.value = !!res.data.ready;
    promptPresets.value = res.data.prompt_presets || [];
  } catch (error) {
    message.error('读取模型配置失败');
  }
};

const openConfig = async () => {
  await loadConfig();
  configVisible.value = true;
};

const saveConfig = async () => {
  if (savingConfig.value) return;
  savingConfig.value = true;
  try {
    const res = await request.post('/api/system_config/general', { agent_config: config.value });
    if (res.code !== 200) throw new Error(res.message || '保存失败');
    message.success('模型设置已保存');
    configVisible.value = false;
    await loadConfig();
  } catch (error) {
    message.error(error.message || '保存失败');
  } finally {
    savingConfig.value = false;
  }
};

const fetchModels = async () => {
  loadingModels.value = true;
  try {
    const res = await request.post('/api/agent/models', {
      base_url: config.value.base_url,
      api_key: config.value.api_key
    });
    if (res.code !== 200) throw new Error(res.message || '拉取失败');
    modelList.value = (res.data && res.data.models) || [];
    if (!modelList.value.length) message.warning('接口未返回模型列表，请手动填写模型名称');
    else message.success('已拉取 ' + modelList.value.length + ' 个模型');
  } catch (error) {
    message.error(error.message || '拉取模型列表失败');
  } finally {
    loadingModels.value = false;
  }
};

const loadConversations = async () => {
  try {
    const res = await request.get('/api/agent/conversations');
    conversations.value = (res.data && res.data.items) || [];
  } catch (error) {
    message.error('读取会话列表失败');
  }
};

const loadMessages = async (conversationId, forceScroll = false) => {
  if (!conversationId) {
    messages.value = [];
    return;
  }
  try {
    const res = await request.get('/api/agent/conversations/' + conversationId + '/messages');
    if (res.code !== 200) throw new Error(res.message || '读取会话内容失败');
    messages.value = ((res.data && res.data.items) || []).map((item) => ({
      role: item.role,
      content: item.content
    }));
    scrollToBottom(forceScroll);
  } catch (error) {
    message.error(error.message || '读取会话内容失败');
  }
};

const rememberConversation = (conversationId) => {
  if (conversationId) localStorage.setItem(CONVERSATION_KEY, conversationId);
  else localStorage.removeItem(CONVERSATION_KEY);
};

const rememberRun = (conversationId, runId, continuation = false) => {
  if (conversationId && runId) {
    localStorage.setItem(RUN_KEY, JSON.stringify({
      conversationId, runId, continuation: !!continuation
    }));
  } else {
    localStorage.removeItem(RUN_KEY);
  }
};

const savedRun = () => {
  try {
    const value = JSON.parse(localStorage.getItem(RUN_KEY) || 'null');
    return value && value.runId ? value : null;
  } catch (error) {
    return null;
  }
};

const clearRun = () => {
  if (pollTimer.value) {
    clearInterval(pollTimer.value);
    pollTimer.value = null;
  }
  currentRun.value = null;
  runEvents.value = [];
  pollCount.value = 0;
};

const selectConversation = async (conversationId) => {
  const changed = conversationId !== activeConversationId.value;
  if (changed) {
    clearRun();
    rememberRun('', '');
    activeConversationId.value = conversationId;
    rememberConversation(conversationId);
    following.value = true;
  }
  await Promise.all([loadMessages(conversationId, changed), loadActions()]);
};

const newConversation = () => {
  clearRun();
  activeConversationId.value = '';
  messages.value = [];
  pendingActions.value = [];
  draft.value = '';
  following.value = true;
  rememberConversation('');
  rememberRun('', '');
};

const useSample = (text) => {
  draft.value = text;
};

const useQuick = (item) => {
  draft.value = item.content || '';
};

const assetUrl = (kind, id) => '/api/agent/' + (kind === 'skill' ? 'skills' : 'prompts') + (id ? '/' + id : '');

const resetForm = (kind) => {
  assets[kind].form = { id: '', name: '', description: '', content: '', enabled: true };
};

const startCreate = (kind) => {
  resetForm(kind);
};

const loadAssets = async (kind) => {
  const state = assets[kind];
  state.loading = true;
  try {
    const res = await request.get(assetUrl(kind));
    if (res.code !== 200) throw new Error(res.message || '读取失败');
    state.items = (res.data && res.data.items) || [];
  } catch (error) {
    message.error(error.message || '读取' + (kind === 'skill' ? '技能' : '快捷指令') + '失败');
  } finally {
    state.loading = false;
  }
};

const openAssets = async () => {
  assetsVisible.value = true;
  promptDraft.value = config.value.system_prompt || '';
  await Promise.all([loadAssets('skill'), loadAssets('prompt'), loadMcp()]);
};

const editAsset = (kind, item) => {
  assets[kind].form = {
    id: item.id,
    name: item.name,
    description: item.description,
    content: item.content,
    enabled: item.enabled
  };
};

const saveAsset = async (kind) => {
  const state = assets[kind];
  const form = state.form;
  if (!form.name.trim() || !form.content.trim()) {
    message.warning('名称与正文不能为空');
    return;
  }
  state.saving = true;
  try {
    const res = await request.post(assetUrl(kind), form);
    if (res.code !== 200) throw new Error(res.message || '保存失败');
    message.success('已保存');
    resetForm(kind);
    await loadAssets(kind);
  } catch (error) {
    message.error(error.message || '保存失败');
  } finally {
    state.saving = false;
  }
};

const toggleAsset = async (kind, item, checked) => {
  try {
    const res = await request.post(assetUrl(kind), { ...item, enabled: checked });
    if (res.code !== 200) throw new Error(res.message || '更新失败');
    item.enabled = checked;
  } catch (error) {
    message.error(error.message || '更新失败');
  }
};

const removeAsset = async (kind, item) => {
  try {
    const res = await request.delete(assetUrl(kind, item.id));
    if (res.code !== 200) throw new Error(res.message || '删除失败');
    message.success('已删除');
    resetForm(kind);
    await loadAssets(kind);
  } catch (error) {
    message.error(error.message || '删除失败');
  }
};

const viewAsset = async (item) => {
  viewItem.value = { ...item, files: [] };
  viewVisible.value = true;
  if (!item.file_count) return;
  try {
    const res = await request.get('/api/agent/skills/' + item.id + '/files');
    if (res.code !== 200) throw new Error(res.message || '读取失败');
    viewItem.value = { ...item, files: (res.data && res.data.items) || [] };
  } catch (error) {
    message.error(error.message || '读取附属文件失败');
  }
};

const downloadUrl = (id, path) => '/api/agent/skills/' + id + '/files/'
  + String(path || '').split('/').map((part) => encodeURIComponent(part)).join('/');

const applySkill = (value) => {
  if (!value) return;
  // 当作「插入命令」入口：填入 /skill:名称 前缀后把下拉恢复为占位状态。
  const rest = draft.value.replace(/^\/skill:[a-z0-9-]+\s*/, '');
  draft.value = '/skill:' + value + ' ' + rest;
  forcedSkill.value = undefined;
};

const importSkill = async (file) => {
  const form = new FormData();
  form.append('file', file);
  importing.value = true;
  try {
    const res = await request.post('/api/agent/skills/import', form);
    if (res.code !== 200) throw new Error(res.message || '导入失败');
    const data = res.data || {};
    const imported = data.imported || [];
    const skipped = data.skipped || [];
    if (imported.length) {
      const names = imported.map((item) => item.name
        + (item.updated ? '（更新）' : '')
        + (item.files ? '（' + item.files + ' 个附件）' : '')).join('、');
      message.success('已导入 ' + imported.length + ' 个技能：' + names);
    }
    if (skipped.length) {
      message.warning('跳过 ' + skipped.length + ' 个：'
        + skipped.map((item) => item.name + '（' + item.reason + '）').join('；'));
    }
    if (!imported.length && !skipped.length) message.info('没有可导入的技能');
    await loadAssets('skill');
  } catch (error) {
    message.error(error.message || '导入失败');
  } finally {
    importing.value = false;
  }
};

const uploadSkill = (file) => {
  importSkill(file);
  return false;
};

const saveSystemPrompt = async () => {
  savingPrompt.value = true;
  try {
    const res = await request.post('/api/system_config/general', {
      agent_config: { ...config.value, system_prompt: promptDraft.value }
    });
    if (res.code !== 200) throw new Error(res.message || '保存失败');
    message.success('提示词已保存，下一次提问生效');
    await loadConfig();
  } catch (error) {
    message.error(error.message || '保存失败');
  } finally {
    savingPrompt.value = false;
  }
};

const loadMcp = async () => {
  try {
    const res = await request.get('/api/agent/mcp');
    if (res.code !== 200) throw new Error(res.message || '读取失败');
    const servers = (res.data && res.data.mcpServers) || {};
    mcpText.value = JSON.stringify({ mcpServers: servers }, null, 2);
    mcpTestResult.value = null;
  } catch (error) {
    message.error(error.message || '读取 MCP 配置失败');
  }
};

const saveMcp = async () => {
  const servers = parseMcp();
  if (!servers) {
    message.error('配置需要包含合法的 mcpServers 对象');
    return;
  }
  savingMcp.value = true;
  try {
    const res = await request.post('/api/agent/mcp', { mcpServers: servers });
    if (res.code !== 200) throw new Error(res.message || '保存失败');
    message.success('MCP 配置已保存，新提问生效');
    await loadMcp();
  } catch (error) {
    message.error(error.message || '保存失败');
  } finally {
    savingMcp.value = false;
  }
};

const deleteMcp = async () => {
  const servers = parseMcp();
  if (!servers) {
    message.error('当前 JSON 无法解析，无法删除');
    return;
  }
  const name = mcpTestName.value || Object.keys(servers)[0];
  if (!name || !(name in servers)) {
    message.warning('请先在下拉框选择要删除的服务');
    return;
  }
  const next = { ...servers };
  delete next[name];
  savingMcp.value = true;
  try {
    const res = await request.post('/api/agent/mcp', { mcpServers: next });
    if (res.code !== 200) throw new Error(res.message || '删除失败');
    message.success('已删除 MCP 服务：' + name);
    mcpTestName.value = '';
    await loadMcp();
  } catch (error) {
    message.error(error.message || '删除失败');
  } finally {
    savingMcp.value = false;
  }
};

const testMcp = async () => {
  const servers = parseMcp();
  if (!servers) {
    message.error('请先填写合法的 mcpServers JSON');
    return;
  }
  const name = mcpTestName.value || Object.keys(servers)[0];
  if (!name) {
    message.warning('请先填写一个 MCP 服务');
    return;
  }
  mcpTestName.value = name;
  testingMcp.value = true;
  mcpTestResult.value = null;
  try {
    const res = await request.post('/api/agent/mcp/test', { name, entry: servers[name] });
    if (res.code !== 200) throw new Error(res.message || '测试失败');
    mcpTestResult.value = res.data;
  } catch (error) {
    mcpTestResult.value = { ok: false, error: error.message || '测试失败', tools: [] };
  } finally {
    testingMcp.value = false;
  }
};

// 斜杠命令提示：以 / 开头且未输入空格时弹出命令与技能候选。
const slashIndex = ref(0);
const slashDismissed = ref(false);

const slashQuery = computed(() => {
  const text = draft.value || '';
  if (!text.startsWith('/') || /\s/.test(text)) return null;
  return text.slice(1).toLowerCase();
});

const slashCommands = computed(() => {
  const query = slashQuery.value;
  if (query === null) return [];
  const list = [
    { key: 'cmd:new', command: '/new', kind: '命令', description: '新建一个空白会话', action: 'new' },
    { key: 'cmd:stop', command: '/stop', kind: '命令', description: '暂停当前正在进行的分析', action: 'stop' }
  ];
  assets.skill.items.filter((item) => item.enabled).forEach((item) => {
    list.push({
      key: 'skill:' + item.name,
      command: '/skill:' + item.name,
      kind: '技能',
      description: item.description || '强制使用该技能执行',
      action: 'insert'
    });
  });
  if (!query) return list;
  return list.filter((item) => item.command.slice(1).toLowerCase().includes(query));
});

const showSlash = computed(() => (
  slashQuery.value !== null && !slashDismissed.value && slashCommands.value.length > 0
));

watch(slashQuery, () => {
  slashIndex.value = 0;
  slashDismissed.value = false;
});

const selectSlash = (item) => {
  if (!item) return;
  slashDismissed.value = true;
  if (item.action === 'new') {
    draft.value = '';
    newConversation();
    return;
  }
  if (item.action === 'stop') {
    draft.value = '';
    stopRun();
    return;
  }
  draft.value = item.command + ' ';
  slashIndex.value = 0;
};

const handleKeydown = (event) => {
  if (!showSlash.value) return;
  const total = slashCommands.value.length;
  if (event.key === 'ArrowDown') {
    event.preventDefault();
    slashIndex.value = (slashIndex.value + 1) % total;
  } else if (event.key === 'ArrowUp') {
    event.preventDefault();
    slashIndex.value = (slashIndex.value - 1 + total) % total;
  } else if (event.key === 'Escape') {
    event.preventDefault();
    slashDismissed.value = true;
  }
};

const handleEnter = (event) => {
  if (event && event.shiftKey) return;
  event.preventDefault();
  if (showSlash.value) {
    selectSlash(slashCommands.value[slashIndex.value]);
    return;
  }
  send();
};

const applyRunResult = (data) => {
  currentRun.value = {
    status: data.status,
    error: data.error,
    output: data.output,
    continuation: !!data.continuation
  };
  if (data.events && data.events.length) runEvents.value = runEvents.value.concat(data.events);
  rememberRun(activeConversationId.value, currentRunId.value, !!data.continuation);
  scrollToBottom();
};

const finishRun = async (data) => {
  if (pollTimer.value) {
    clearInterval(pollTimer.value);
    pollTimer.value = null;
  }
  rememberRun('', '');
  // 03：以服务端消息为准刷新会话，确保最终结论落盘并避免本地重复插入。
  await Promise.all([
    loadMessages(activeConversationId.value),
    loadConversations(),
    loadActions()
  ]);
  scrollToBottom();
};

const pollRun = (runId) => {
  currentRunId.value = runId;
  pollCount.value = 0;
  rememberRun(activeConversationId.value, runId);
  const tick = async () => {
    pollCount.value += 1;
    if (pollCount.value > MAX_POLL_TIMES) {
      clearInterval(pollTimer.value);
      pollTimer.value = null;
      rememberRun('', '');
      message.warning('分析耗时过长，已停止轮询，可稍后重新查看会话');
      return;
    }
    try {
      const lastSeq = runEvents.value.length ? runEvents.value[runEvents.value.length - 1].seq : 0;
      const res = await request.get('/api/agent/runs/' + runId, { params: { after_seq: lastSeq } });
      if (res.code !== 200) throw new Error(res.message || '读取运行状态失败');
      applyRunResult(res.data);
      if (['done', 'error', 'stopped'].includes(res.data.status)) {
        await finishRun(res.data);
      }
    } catch (error) {
      clearInterval(pollTimer.value);
      pollTimer.value = null;
      rememberRun('', '');
      message.error(error.message || '读取运行状态失败');
    }
  };
  tick();
  pollTimer.value = setInterval(tick, POLL_INTERVAL);
};

const send = async () => {
  const content = draft.value.trim();
  if (!content || sending.value) return;
  if (!configReady.value) {
    message.warning('请先在模型设置中完成配置');
    return;
  }
  sending.value = true;
  try {
    const res = await request.post('/api/agent/chat', {
      conversation_id: activeConversationId.value || undefined,
      definition_id: definitionId.value || undefined,
      message: content
    });
    if (res.code !== 200) throw new Error(res.message || '提交失败');
    const conversationId = res.data.conversation_id;
    const runId = res.data.run_id;
    if (!alive) {
      // 提交成功后页面已离开：保存会话与运行，回来时自动接续。
      rememberConversation(conversationId);
      rememberRun(conversationId, runId);
      return;
    }
    clearRun();
    activeConversationId.value = conversationId;
    rememberConversation(conversationId);
    messages.value.push({ role: 'user', content });
    draft.value = '';
    following.value = true;
    scrollToBottom(true);
    pollRun(runId);
    loadConversations();
  } catch (error) {
    if (alive) message.error(error.message || '提交失败');
  } finally {
    sending.value = false;
  }
};

const stopRun = async () => {
  if (!currentRun.value || !isRunning.value || stopping.value) return;
  stopping.value = true;
  try {
    const res = await request.post('/api/agent/runs/' + currentRunId.value + '/stop');
    if (res.code !== 200) throw new Error(res.message || '停止失败');
    message.info('已发送暂停请求，当前步骤结束后停止');
  } catch (error) {
    message.error(error.message || '暂停失败');
  } finally {
    stopping.value = false;
  }
};

// 待确认动作：任务下发、资产分组、计划任务与 GitHub 任务都需要人工确认。
const pendingActions = ref([]);
const actionBusy = ref('');

const loadActions = async () => {
  if (!activeConversationId.value) {
    pendingActions.value = [];
    return;
  }
  try {
    const res = await request.get('/agent/actions', {
      params: { conversation_id: activeConversationId.value, status: 'pending' }
    });
    pendingActions.value = res.code === 200 ? (res.data?.items || []) : [];
  } catch (error) {
    pendingActions.value = [];
  }
};

// 动作处理完成后，若平台已发起续跑，自动切换到该运行继续展示过程与结果。
const startResume = async (runId) => {
  if (!runId) return;
  clearRun();
  following.value = true;
  await loadMessages(activeConversationId.value, true);
  currentRun.value = { status: 'pending', error: '', output: '', continuation: true };
  pollRun(runId);
};

const confirmAction = async (item) => {
  actionBusy.value = item.id;
  try {
    const res = await request.post(`/agent/actions/${item.id}/confirm`);
    if (res.code !== 200) throw new Error(res.message || '确认执行失败');
    const data = res.data || {};
    if (data.status === 'failed') {
      message.error('执行失败：' + (data.error || '未知错误'));
    } else {
      message.success('已执行：' + (data.summary || '动作已完成'));
    }
    await loadActions();
    await startResume(data.resume_run_id);
  } catch (error) {
    message.error(error.message || '确认执行失败');
  } finally {
    actionBusy.value = '';
  }
};

const cancelAction = async (item) => {
  actionBusy.value = item.id;
  try {
    const res = await request.post(`/agent/actions/${item.id}/cancel`);
    if (res.code !== 200) throw new Error(res.message || '取消失败');
    const data = res.data || {};
    message.info('已取消该动作');
    await loadActions();
    await startResume(data.resume_run_id);
  } catch (error) {
    message.error(error.message || '取消失败');
  } finally {
    actionBusy.value = '';
  }
};

const applyQueryPrompt = () => {
  const value = typeof route.query.q === 'string' ? route.query.q.trim() : '';
  if (!value) return;
  draft.value = value;
  router.replace({ path: '/agent' });
};

// 工作空间：文件按会话隔离，Agent 与用户共用。
const workspaceVisible = ref(false);
const wsLoading = ref(false);
const wsUploading = ref(false);
const wsFiles = ref([]);
const wsLimits = ref({});
const wsColumns = [
  { title: '文件', dataIndex: 'path', key: 'path' },
  { title: '大小', key: 'size', width: 90 },
  { title: '来源', key: 'source', width: 100 },
  { title: '更新时间', dataIndex: 'updated_at', key: 'updated_at', width: 160 },
  { title: '操作', key: 'action', width: 120 }
];

const formatSize = bytes => {
  const value = Number(bytes) || 0;
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / 1024 / 1024).toFixed(2)} MB`;
};

const openWorkspace = async () => {
  workspaceVisible.value = true;
  await loadWorkspace();
};

const loadWorkspace = async () => {
  if (!activeConversationId.value) {
    wsFiles.value = [];
    return;
  }
  wsLoading.value = true;
  try {
    const res = await request.get(`/agent/conversations/${activeConversationId.value}/files`);
    if (res.code !== 200) throw new Error(res.message || '读取工作空间失败');
    wsFiles.value = res.data?.items || [];
    wsLimits.value = { max_file_mb: res.data?.max_file_mb, max_files: res.data?.max_files };
  } catch (error) {
    message.error(error.message || '读取工作空间失败');
  } finally {
    wsLoading.value = false;
  }
};

const uploadWorkspaceFile = async file => {
  if (!activeConversationId.value) return false;
  wsUploading.value = true;
  try {
    const form = new FormData();
    form.append('file', file);
    const res = await request.post(
      `/agent/conversations/${activeConversationId.value}/files`, form,
      { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 120000 }
    );
    if (res.code !== 200) throw new Error(res.message || '上传失败');
    message.success(`已上传 ${res.data.path}`);
    await loadWorkspace();
  } catch (error) {
    message.error(error.message || '上传失败');
  } finally {
    wsUploading.value = false;
  }
  return false;
};

const downloadWorkspaceFile = record => {
  const base = `/api/agent/conversations/${activeConversationId.value}/files/`;
  window.open(base + record.path.split('/').map(encodeURIComponent).join('/'), '_blank');
};

const deleteWorkspaceFile = async record => {
  try {
    const res = await request.delete(
      `/agent/conversations/${activeConversationId.value}/files/${record.path.split('/').map(encodeURIComponent).join('/')}`
    );
    if (res.code !== 200) throw new Error(res.message || '删除失败');
    message.success('已删除');
    await loadWorkspace();
  } catch (error) {
    message.error(error.message || '删除失败');
  }
};

const removeConversation = record => {
  Modal.confirm({
    title: '删除会话',
    content: `将删除「${record.title || '未命名会话'}」的全部消息、运行记录与工作空间文件，且无法恢复。`,
    okText: '删除',
    okType: 'danger',
    cancelText: '取消',
    onOk: async () => {
      const res = await request.delete(`/agent/conversations/${record.id}`);
      if (res.code !== 200) throw new Error(res.message || '删除失败');
      message.success('会话已删除');
      if (activeConversationId.value === record.id) {
        activeConversationId.value = '';
        messages.value = [];
        pendingActions.value = [];
        clearRun();
        rememberConversation('');
        rememberRun('', '');
      }
      await loadConversations();
    }
  });
};

const restoreState = async () => {
  const savedId = localStorage.getItem(CONVERSATION_KEY);
  if (!savedId || !conversations.value.some((item) => item.id === savedId)) {
    rememberConversation('');
    rememberRun('', '');
    return;
  }
  activeConversationId.value = savedId;
  following.value = true;
  await Promise.all([loadMessages(savedId, true), loadActions()]);
  const saved = savedRun();
  if (saved && saved.conversationId === savedId) {
    currentRun.value = { status: 'pending', error: '', output: '', continuation: !!saved.continuation };
    pollRun(saved.runId);
  }
};

onMounted(async () => {
  await loadConfig();
  await Promise.all([loadConversations(), loadAssets('prompt'), loadDefinitions()]);
  applyQueryPrompt();
  await restoreState();
});

onBeforeUnmount(() => {
  alive = false;
  clearRun();
});
</script>

<style scoped>
.agent-page { display: flex; flex-direction: column; height: calc(100vh - 140px); min-height: 460px; overflow: hidden; padding: 24px; }
.agent-heading { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; flex-wrap: wrap; }
.agent-heading h1 { font-size: 22px; font-weight: 650; margin: 0 0 6px; color: var(--xx-text); }
.agent-heading p { margin: 0; color: var(--xx-text-muted); line-height: 1.7; }
.head-actions { display: flex; align-items: center; gap: 8px; }
.config-tip { margin-top: 16px; }

.agent-body { display: flex; gap: 16px; margin-top: 16px; flex: 1; min-height: 0; }

.conv-list {
  width: 220px; flex-shrink: 0; overflow-y: auto;
  border: 1px solid var(--xx-border); border-radius: 10px; background: #fafafa; padding: 8px;
}
.conv-item { position: relative; padding: 10px 26px 10px 10px; border-radius: 8px; cursor: pointer; transition: background .2s ease; }
.conv-del {
  position: absolute; top: 8px; right: 6px; width: 18px; height: 18px; line-height: 16px;
  border: 0; border-radius: 9px; background: transparent; color: #94a3b8;
  font-size: 15px; cursor: pointer; opacity: 0; transition: opacity .15s ease;
}
.conv-item:hover .conv-del { opacity: 1; }
.conv-del:hover { background: #fee2e2; color: #dc2626; }
.conv-item:hover { background: #f0fdfa; }
.conv-item.active { background: #ccfbf1; }
.conv-title { font-size: 13.5px; color: var(--xx-text); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.conv-time { font-size: 11px; color: #94a3b8; margin-top: 2px; }
.conv-empty { color: #94a3b8; font-size: 12.5px; text-align: center; padding: 24px 0; }

.chat { flex: 1; min-width: 0; display: flex; flex-direction: column; border: 1px solid var(--xx-border); border-radius: 10px; overflow: hidden; }
.chat-scroll { flex: 1; overflow-y: auto; padding: 16px; background: #fff; }
.chat-empty { color: var(--xx-text-muted); font-size: 13.5px; line-height: 2; }
.sample { cursor: pointer; margin: 0 8px 8px 0; }

.bubble { margin-bottom: 14px; max-width: 860px; }
.bubble-role { font-size: 11px; color: #94a3b8; margin-bottom: 4px; }
.bubble-text { white-space: pre-wrap; word-break: break-word; font-size: 13.5px; line-height: 1.8; padding: 10px 14px; border-radius: 10px; background: #f8fafc; border: 1px solid var(--xx-border); }
.bubble.user .bubble-text { background: #ecfdf5; border-color: #bbf7d0; }
.system-notice { display: flex; justify-content: center; margin: 4px 0 14px; }
.system-notice-text {
  max-width: 760px; padding: 6px 12px; border-radius: 8px;
  border: 1px dashed #cbd5e1; background: #f1f5f9; color: #64748b;
  font-size: 12px; line-height: 1.7; white-space: pre-wrap; text-align: center;
}

/* Markdown 正文：表格、代码块、列表按常见对话样式渲染 */
.markdown { white-space: normal; }
.markdown :deep(p) { margin: 0 0 8px; }
.markdown :deep(p:last-child) { margin-bottom: 0; }
.markdown :deep(h1), .markdown :deep(h2), .markdown :deep(h3),
.markdown :deep(h4), .markdown :deep(h5), .markdown :deep(h6) { margin: 14px 0 8px; font-size: 15px; font-weight: 650; line-height: 1.5; }
.markdown :deep(h1:first-child), .markdown :deep(h2:first-child), .markdown :deep(h3:first-child) { margin-top: 0; }
.markdown :deep(ul), .markdown :deep(ol) { margin: 6px 0 10px; padding-left: 22px; }
.markdown :deep(li) { margin: 2px 0; }
.markdown :deep(code) {
  padding: 1px 5px; border-radius: 4px; background: #eef2f7; color: #0f172a;
  font-family: Consolas, Monaco, monospace; font-size: 12.5px;
}
.markdown :deep(pre) {
  margin: 8px 0; padding: 10px 12px; border-radius: 8px; background: #0f172a; overflow: auto;
}
.markdown :deep(pre code) { background: transparent; color: #e2e8f0; padding: 0; font-size: 12px; line-height: 1.7; }
.markdown :deep(table) { width: 100%; border-collapse: collapse; margin: 8px 0 12px; font-size: 12.5px; }
.markdown :deep(th), .markdown :deep(td) { border: 1px solid #e2e8f0; padding: 6px 9px; text-align: left; vertical-align: top; }
.markdown :deep(th) { background: #f1f5f9; font-weight: 600; }
.markdown :deep(tr:nth-child(even) td) { background: #fafcff; }
.markdown :deep(blockquote) { margin: 8px 0; padding: 6px 12px; border-left: 3px solid #99f6e4; background: #f0fdfa; color: #0f766e; }
.markdown :deep(a) { color: #0d9488; text-decoration: underline; }
.markdown :deep(hr) { border: 0; border-top: 1px solid var(--xx-border); margin: 12px 0; }
.markdown :deep(img) { max-width: 100%; }

.ws-toolbar { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 8px; }
.ws-note { margin: 0 0 12px; font-size: 12.5px; color: var(--xx-text-muted); line-height: 1.7; }
.hint { font-size: 12px; color: var(--xx-text-muted); }

.run-panel { border: 1px dashed var(--xx-border); border-radius: 10px; padding: 12px; margin-bottom: 14px; background: #fcfcfd; }
.run-head { display: flex; align-items: center; gap: 10px; }
.run-title { font-size: 13px; font-weight: 600; color: var(--xx-text); }
.steps { margin-top: 10px; display: flex; flex-direction: column; gap: 8px; }
.step-title { display: flex; align-items: center; gap: 6px; font-size: 13px; color: var(--xx-text); }
.tool-name { font-family: Consolas, monospace; }
.step-args, .step-result {
  margin: 6px 0 0; padding: 8px 10px; border-radius: 6px; background: #0f172a; color: #cbd5e1;
  font-size: 11.5px; line-height: 1.6; max-height: 180px; overflow: auto; white-space: pre-wrap; word-break: break-all;
}
.step-result { background: #f1f5f9; color: #334155; border: 1px solid var(--xx-border); }
.step-note { font-size: 12.5px; color: var(--xx-text-muted); }
.step-note.error { color: #dc2626; }

.composer-area { position: relative; border-top: 1px solid var(--xx-border); background: #fff; }
.back-latest {
  position: absolute; top: -42px; right: 16px; z-index: 6;
  display: flex; align-items: center; gap: 5px; height: 30px; padding: 0 12px;
  border: 1px solid var(--xx-border); border-radius: 15px; background: #fff;
  color: #0f766e; font-size: 12.5px; cursor: pointer;
  box-shadow: 0 4px 12px rgba(15, 23, 42, .12);
}
.back-latest:hover { background: #f0fdfa; }
.back-latest-arrow { font-size: 13px; line-height: 1; }
.action-panel { padding: 10px 12px 0; display: flex; flex-direction: column; gap: 8px; }
.action-head { display: flex; align-items: baseline; gap: 10px; }
.action-title { font-size: 12.5px; font-weight: 650; color: #b45309; }
.action-hint { font-size: 11.5px; color: #94a3b8; }
.action-card {
  display: flex; align-items: center; gap: 12px; flex-wrap: wrap;
  padding: 9px 12px; border: 1px solid #fde68a; border-radius: 8px; background: #fffbeb;
}
.action-main { display: flex; align-items: center; gap: 8px; flex: 1; min-width: 220px; }
.action-summary { font-size: 12.5px; color: var(--xx-text); line-height: 1.6; word-break: break-word; }
.action-error { width: 100%; font-size: 12px; color: #dc2626; }
.action-btns { display: flex; gap: 8px; }
.quick-row { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; padding: 10px 12px 0; }
.quick-label { font-size: 11.5px; color: #94a3b8; }
.quick { cursor: pointer; margin: 0; }
.skill-select { width: 150px; }
.composer { position: relative; display: flex; gap: 10px; padding: 12px; align-items: flex-end; }
.composer :deep(textarea) { resize: none; }
.slash-menu {
  position: absolute; left: 12px; right: 60px; bottom: calc(100% + 2px); z-index: 8;
  max-height: 260px; overflow-y: auto; padding: 6px;
  border: 1px solid var(--xx-border); border-radius: 10px; background: #fff;
  box-shadow: 0 8px 24px rgba(15, 23, 42, .14);
}
.slash-head { padding: 4px 8px 6px; font-size: 11.5px; color: #94a3b8; }
.slash-item {
  display: flex; align-items: baseline; gap: 8px; padding: 6px 8px;
  border-radius: 6px; cursor: pointer;
}
.slash-item.active { background: #f0fdfa; }
.slash-command { font-family: Consolas, Monaco, monospace; font-size: 12.5px; color: #0f766e; white-space: nowrap; }
.slash-kind { flex-shrink: 0; font-size: 11px; color: #64748b; padding: 0 5px; border-radius: 4px; background: #eef2f7; }
.slash-desc { flex: 1; min-width: 0; font-size: 12px; color: #64748b; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

.model-row { display: flex; gap: 8px; }

.asset-tip { color: var(--xx-text-muted); font-size: 12.5px; line-height: 1.8; margin: 0 0 10px; }
.asset-status { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 10px; }
.status-note { font-size: 12px; color: var(--xx-text-muted); line-height: 1.7; }
.builtin-divider { margin: 6px 0 10px; font-size: 12.5px; color: var(--xx-text-muted); }
.builtin-view {
  margin: 0; padding: 12px 14px; border-radius: 8px; background: #f8fafc; border: 1px solid var(--xx-border);
  font-family: Consolas, monospace; font-size: 12.5px; line-height: 1.75; color: #334155;
  white-space: pre-wrap; word-break: break-word; max-height: 380px; overflow: auto;
}
.asset-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 12px; }
.asset-list { display: flex; flex-direction: column; gap: 6px; margin-bottom: 16px; }
.asset-item {
  display: flex; align-items: center; gap: 10px; padding: 8px 10px;
  border: 1px solid var(--xx-border); border-radius: 8px; background: #fafafa;
}
.asset-main { flex: 1; min-width: 0; }
.asset-name { font-size: 13px; color: var(--xx-text); display: flex; align-items: center; gap: 6px; }
.asset-desc { font-size: 12px; color: #94a3b8; margin-top: 2px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.asset-empty { color: #94a3b8; font-size: 12.5px; text-align: center; padding: 16px 0; }
.file-badge { color: #0f766e; font-size: 11.5px; }
.view-files-head { margin: 16px 0 8px; font-size: 13px; color: var(--xx-text); }
.file-list { display: flex; flex-direction: column; gap: 4px; }
.file-item {
  display: flex; justify-content: space-between; gap: 12px; padding: 6px 10px;
  border: 1px solid var(--xx-border); border-radius: 6px; background: #fafafa;
  font-size: 12.5px; color: var(--xx-text); text-decoration: none;
}
.file-item:hover { background: #f0fdfa; }
.file-path { font-family: Consolas, monospace; word-break: break-all; }
.file-size { color: #94a3b8; flex-shrink: 0; }
.asset-form { border-top: 1px dashed var(--xx-border); padding-top: 14px; }
.tiny-tag { font-size: 10.5px; line-height: 16px; padding: 0 5px; margin: 0; }
.mcp-guide {
  margin-bottom: 12px; padding: 12px 14px; border-radius: 8px;
  background: #f8fafc; border: 1px solid var(--xx-border);
  color: #475569; font-size: 12.5px; line-height: 1.8;
}
.mcp-guide-title { font-weight: 600; color: var(--xx-text); margin-bottom: 6px; }
.mcp-guide-list { margin: 0; padding-left: 18px; }
.mcp-guide-list li { margin-bottom: 4px; }
.mcp-guide-list ul { margin: 4px 0 0; padding-left: 18px; }
.mcp-guide code {
  padding: 1px 4px; border-radius: 4px; background: #e2e8f0;
  font-family: Consolas, monospace; font-size: 11.5px; color: #0f172a;
}
.mcp-example-box { margin-top: 8px; }
.mcp-example-box summary { cursor: pointer; color: #0f766e; font-size: 12.5px; }
.mcp-example {
  margin: 8px 0 0; padding: 10px 12px; border-radius: 6px; background: #0f172a; color: #e2e8f0;
  font-family: Consolas, monospace; font-size: 12px; line-height: 1.65; overflow: auto;
  white-space: pre;
}
.mcp-op-tip { margin: 8px 0 0; }
.code-editor :deep(textarea) { font-family: Consolas, monospace; font-size: 12.5px; line-height: 1.7; }
.mcp-result {
  margin-top: 10px; padding: 10px 12px; border-radius: 8px; background: #ecfdf5;
  border: 1px solid #bbf7d0; font-size: 12.5px; line-height: 1.8; color: #065f46;
}
.mcp-result.error { background: #fef2f2; border-color: #fecaca; color: #b91c1c; }
.mcp-tool { font-family: Consolas, monospace; font-size: 11.5px; margin-top: 4px; word-break: break-all; }

@media (max-width: 900px) {
  .agent-page { padding: 14px; }
  .conv-list { display: none; }
}
</style>
