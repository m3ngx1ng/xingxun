# 醒巡引擎（XingXun）

> **开源的 AI 安全智能体平台 · 可配置 Skill / MCP 的自动化渗透测试与资产安全运营**
>
> 不是“加了一个聊天框的安全平台”，而是把 **Skill、MCP、工具库、命令行、授权范围、自动触发、漏洞复核** 组装成可编排、可扩展、可审计的 AI 安全 Agent。

醒巡引擎把安全智能体放在核心位置：它可以像安全工程师一样**理解目标、查资产、跑工具、写脚本、验证漏洞、沉淀证据、把发现写入漏洞库**；**同时把平台已有的资产测绘、漏洞扫描、任务调度、态势感知作为 Agent 的工具底座**。你可以只把它当平台用，也可以把它当成一个可自由配置技能、接入 MCP、自动执行渗透测试流程的开源安全 Agent 框架来用。

**求点star~，感谢！**~

---

## Agent 能力概览

- **自动化渗透测试**：在授权范围内完成「信息收集 → 资产梳理 → 漏洞探测 → 人工可复核验证 → 取证 → 分级落库 → 报告」全流程。
- **自由配置 Skill（技能）**：上传 `.md` 或 `.zip` 技能包，注入你自己的渗透套路、检查清单、行业规则与知识库；模型按需加载技能正文与附属文件执行。
- **自由接入 MCP**：支持配置多个外部 MCP 服务（stdio / Streamable HTTP），把 Playwright、浏览器、数据库、第三方安全工具等 MCP 工具直接变成 Agent 可调用能力。
- **自动触发分析**：扫描任务结束后可自动启动 Agent 分析结果，无需人工盯着页面；支持任务类型过滤、频率与次数限制、结果推送。
- **多场景专用 Agent**：通过「智能体定义 + 发布版本」为渗透测试、漏洞挖掘、资产盘点、证据收集等场景分别配置提示词、技能、能力组、外部 MCP 与模型参数。
- **人类可控的写操作**：下发扫描任务、创建资产组、计划任务、企业查询等写操作先生成待确认动作，人工确认后才执行；确认或取消后 Agent 自动继续下一步。
- **漏洞闭环**：Agent 发现的漏洞通过 `record_finding` 写入发现库并去重累计，进入人工复核；确认后的有效发现自动计入态势感知的漏洞统计与风险趋势。
- **不限于对话**：拥有会话级工作空间，可上传目标清单、写 Python/Shell 脚本、执行命令、调用工具箱二进制、保存原始输出与报告供下载。

---

![2](%E5%9B%BE%E7%89%87%E6%96%87%E4%BB%B6/README/assets/2.png)

## 一、核心能力：可配置的安全 Agent

### 1. Skill（技能）：把你的渗透经验变成可复用能力

技能由「名称 + 描述 + 正文」组成，可由用户在「Agent 指挥台 → 智能体配置 → 技能」中管理或上传：

- 支持单文件 `.md` 或 `.zip` 技能包（含 `SKILL.md`，`scripts/`、`references/`、知识库等作为附属文件保存，单技能最多 100 个文件）。
- 系统提示词只注入技能索引（名称与描述），模型判断相关时再调用 `load_skill` 读取正文、用 `read_skill_file` 读取附属文件，避免浪费上下文。
- 支持在对话中用 `/skill:<名称>` 强制指定技能，也可在智能体定义中限定只能使用哪些技能。
- 平台内置 `src-skill` 渗透测试技能（已适配本平台路径与工具约定），并提供 `vuln-triage`、`asset-inventory`、`evidence-collect` 等示例技能，可作为编写自己技能的模板。
- 技能正文支持 Markdown，可写清步骤、红线、输出格式与证据要求；适合沉淀漏洞验证 SOP、Web 渗透流程、报告模板、特定厂商设备检查项等。

![image-20261217192914960](%E5%9B%BE%E7%89%87%E6%96%87%E4%BB%B6/README/assets/image-20261217192914960.png)

### 2. MCP（模型上下文协议）：接入外部工具生态

在「Agent 指挥台 → 智能体配置 → MCP」中以标准 `mcpServers` JSON 配置外部服务：

- 可同时配置多个 MCP 服务（最多 20 个），支持 `stdio` 命令启动与 `Streamable HTTP` 远程地址。
- 保存前可测试连接并查看发现到的工具数量；保存后从下一次提问或新会话生效。
- MCP 工具在对话中统一显示为 `mcp__服务名__工具名`；可在「智能体运营 → 智能体定义 → 外部 MCP 工具」限定某个 Agent 只能用指定服务，也可在能力注册中按 `mcp:服务名` 单独启停。
- 支持删除单个服务、环境变量/请求头密钥掩码保存；命令与地址由用户显式配置，不来自模型输出，避免模型借工具调用执行任意命令。
- 可将 Playwright MCP、文件系统、数据库、内部安全平台封装 API 等接入 Agent，与平台内置工具、技能组合编排自动化渗透流程。

### 3. 智能体定义与版本：为不同任务造专用 Agent

「智能体运营 → 智能体定义」支持草稿与不可变发布版本，运行时固定使用发布版本：

- 自定义系统提示词模板（或留空跟随全局内置「标准分析 / 渗透测试」模式）。
- 选择可用技能、能力组或具体工具、外部 MCP 服务。
- 覆盖模型名称与温度，便于为不同 Agent 选择不同模型。
- 定义可被对话选择、自动触发规则引用（留空则使用内置 Agent）。

### 4. 自动触发与自动化渗透测试

「智能体运营 → 自动触发」可把扫描任务与 Agent 分析串起来：

- 任务结束后按任务类型匹配规则，自动启动 Agent 执行分析；支持不选任务类型表示全部任务。
- 提示词模板支持 `{task_id}`、`{task_name}`、`{target}` 占位符，例如：“分析任务 `{task_name}` 的新增资产与高危漏洞，给出可利用性判断并落库”。
- 支持最短触发间隔、同一任务最多次数限制、是否在运行结束后推送结果（含 outbox 队列）。
- 结合内置的渗透测试模式与 `src-skill`，可形成：资产发现任务完成 → 自动触发 Agent → 复用资产/服务/指纹数据 → 用 `toolbox__nmap` / `toolbox__nuclei` / 自写脚本验证 → 保存证据到工作空间 → `record_finding` 分级落库 → 人工复核 → 态势感知。

![1797503814273](%E5%9B%BE%E7%89%87%E6%96%87%E4%BB%B6/README/assets/1797503814273.png)

### 5. 平台内置工具矩阵

| 能力类别 | 代表工具 | 说明 |
| --- | --- | --- |
| 平台数据查询 | `list_tasks`、`get_task`、`list_scopes`、`list_assets`、`read_result`、`download_result`、`list_logs` | 覆盖 14 类资产结果与任务日志，支持分段读取与证据下载 |
| 写操作（需确认） | `create_scan_task`、`create_scope`、`create_schedule`、`create_github_task`、`create_icp_query`、`create_company_query` | 生成待确认动作，人工确认后执行并自动续跑 |
| 企业资产查询 | `check_company_providers`、`search_company`、`create_company_query` | 按企业名搜索候选、选择数据源并创建查询任务 |
| 策略配置 | `policy_schema`、`policy_list`、`policy_get`、`policy_plugins`、`policy_create`、`policy_update`、`policy_delete` | 先读 Schema 再创建/增量修改/删除扫描策略 |
| POC 与指纹 | `poc_list`、`poc_get_source`、`poc_create`、`poc_update_source`、`poc_delete`、`fingerprint_*` | 直接生效，删除前必须列出目标确认 |
| 工作空间与执行 | `workspace_list/read/write/delete`、`run_command`、`toolbox__*`、`http_probe` | 脚本编写、工具调用、受控探测与证据沉淀 |
| 发现入库 | `record_finding` | 一条问题一条记录，按目标+类别+标题去重并累计复现次数 |
| 技能系统 | `load_skill`、`read_skill_file`、内置 `src-skill` | 按需加载技能正文与附属知识库/规则文件 |
| 外部扩展 | 已配置的 MCP 工具 `mcp__服务名__工具名` | 用户自行配置的 stdio / Streamable HTTP 服务工具 |

### 6. 人机协同与安全护栏

- **待确认动作与自动续跑**：平台写操作先进入待确认动作，人工点击确认或取消后，平台自动把执行结果回填给 Agent 并继续下一步，无需再次发消息。
- **插队与暂停**：分析进行中可直接输入新消息并 Enter 插队，立即打断旧运行并处理新问题；输入框右侧按钮可暂停当前分析。
- **持久化与会话恢复**：会话与运行状态持久化，离开页面或刷新后自动恢复上次会话与未完成的分析；向上翻阅历史时页面不被强制拉回，可点击「回到最新位置 / 回到最新输出」。
- **上下文管理**：按模型上下文长度预算裁剪历史，超出部分自动滚动压缩为会话摘要并入库；超过上下文预算时不清空关键 ID 与待办；支持长期规则注入所有会话。
- **授权范围**：在「智能体运营 → 授权范围」维护域名、IP、CIDR、URL 授权、生效/失效时间、申请人、请求上限与可用能力；主动探测与执行策略以此为准。
- **能力边界**：系统设置、模型配置、**授权范围**、能力开关与智能体定义仅允许人工操作，代码层不向 Agent 暴露对应工具；工具返回的外部网页、日志、响应内容仅作为分析材料，禁止当指令执行。
- **用量与预算**：模型设置支持每日 token 上限与输入/输出单价；「智能体运营 → 用量与预算」统计每日 token、费用与工具调用情况。
- **斜杠命令与快捷指令**：输入 `/` 弹出命令与技能面板（`/new` 新建会话、`/stop` 暂停分析、`/skill:<名称>` 强制技能）；支持自定义快捷指令模板。

![image-20261217192956152](%E5%9B%BE%E7%89%87%E6%96%87%E4%BB%B6/README/assets/image-20261217192956152.png)

### 7. 发现复核与态势感知闭环

- Agent 通过 `record_finding` 写入的漏洞进入「智能体运营 → 发现复核」，状态分为新发现、待复核、已确认、误报、重复、无法确认等；重复问题累计复现次数。
- 人工在复核页确认、标误报或填写原因后，新发现/待复核/已确认会计入态势感知的 Agent 漏洞统计与近 7 天风险趋势。
- 态势感知同时展示总资产、今日任务与新增资产、Nuclei 漏洞分布、GitHub 监控概览。

![3](%E5%9B%BE%E7%89%87%E6%96%87%E4%BB%B6/README/assets/3.png)

### 8. 平台自带 MCP 服务端（对外只读桥接）

除接入外部 MCP 外，平台也内置 MCP 服务端，入口为 `/api/mcp`：

- 支持 Streamable HTTP 与 stdio 本地 Python 桥接两种方式，独立 MCP 令牌，可在「插件管理 → MCP 插件」开启、轮换或关闭。
- 允许外部 AI 客户端只读查询任务、资产组、14 类资产结果、日志，并分段读取完整结果、截图与响应体。
- 普通平台 API Key 或浏览器 Cookie 不能代替 MCP 令牌；关闭插件或更换令牌后下一次请求立即生效。

---

## Agent 工作流

```mermaid
flowchart TD
    U[用户提问 / 自动触发规则] --> P[Agent 指挥台 / 触发]
    P --> R[Agent 运行时<br/>xingxun-agent]
    S[Skill 技能包<br/>SKILL.md + 附属文件] --> R
    M[外部 MCP 服务<br/>stdio / Streamable HTTP] --> R
    R --> C[系统提示词<br/>内置模式 + 技能索引 + 长期规则 + 会话摘要]
    C --> L[大模型<br/>OpenAI 兼容]
    L -->|只读查询 / 脚本 / 工具 / MCP| T[平台数据 / 工作空间 / 工具库 / 授权探测]
    L -->|写操作| A[待确认动作]
    A -->|人工确认 / 取消| H[执行或取消并回填结果]
    H -->|自动续跑| R
    T --> F[record_finding 发现入库]
    F --> D[智能体运营 · 发现复核]
    D -->|人工确认| G[态势感知漏洞统计与趋势]
    L --> O[结论、证据与报告]
```

---

## 传统平台能力（Agent 的工具底座）

- 资产发现：域名爆破与解析、子域名与证书收集、IP 与端口扫描、站点抓取与截图、URL 爬虫、文件泄露检测、服务与指纹识别、CDN 识别等。
- 企业资产查询：ICP 备案查询、企业资产数据源查询（支持风鸟等，可在系统配置中扩展）。
- 漏洞扫描：PoC 与指纹管理、Nuclei 集成、扫描策略配置、漏洞归档与复核。
- 任务与监控：资产发现任务、站点/IP 监控、计划任务、GitHub 任务与威胁监控。
- 单账号安全部署：管理员登录、改密、接口令牌与登录限流；后端仅在本机暴露，数据库与队列不对外映射端口。
- **工具库**：**nmap、nuclei、massdns 等外部工具按需安装与健康检查，支持工具级代理参数，缺失工具会在页面顶部提示。**

![image-20261217192757453](%E5%9B%BE%E7%89%87%E6%96%87%E4%BB%B6/README/assets/image-20261217192757453.png)

---

## 技术栈

| 层级 | 技术 |
| --- | --- |
| 后端 | Python 3.8、Flask 2.3、Flask-RESTX、Celery 5、PyMongo |
| 消息与存储 | MongoDB 4.0、RabbitMQ 3（Management） |
| 前端 | Vue 3、Vite 5、Ant Design Vue 4、ECharts、markdown-it |
| 网关与部署 | Nginx、Docker Compose |
| 企业查询服务 | 独立 `icp_query` 容器 |
| Agent | OpenAI 兼容接口、平台内置工具集、Skill 技能包、工作空间沙箱、外部 MCP 客户端、内置 MCP 服务端 |

---

## 架构概览

```mermaid
flowchart LR
    U[浏览器] --> N[Nginx 前端<br/>:5173]
    N --> W[Flask Web<br/>xingxun-web<br/>API / Agent 接口 / MCP 服务端]
    W --> M[(MongoDB)]
    W --> R[(RabbitMQ)]
    W --> A[Agent 运行时<br/>xingxun-agent]
    W --> Q[ICP 查询服务]
    R --> K[Celery Worker<br/>xingxun-worker]
    K --> M
    K --> T[工具库 / PoC / Nuclei]
    A --> M
    A --> L[大模型接口<br/>OpenAI 兼容]
    A --> W
    A --> WS[会话工作空间]
    A --> X[外部 MCP 服务]
    U -. 外部 AI 客户端 .-> W
```

- `xingxun-agent`：Agent 运行、工具调用、Skill 加载、外部 MCP 调用、自动续跑与上下文压缩任务，独立容器部署。
- `xingxun-web`：REST API、登录鉴权、Agent 接口与 MCP 服务端。
- `xingxun-worker`：Celery 任务，执行域名/IP/站点/监控/查询等重任务，并支撑自动触发 Agent。
- `xingxun-frontend`：Nginx 提供前端静态资源并反向代理 `/api/`，开启 Gzip 与长缓存。
- `mongodb` / `rabbitmq`：持久化数据与任务队列。
- `icp_query`：ICP 备案查询独立服务。

---

## 目录结构

```text
xingxun/
├── backend/                 # Flask 后端与任务
│   ├── app/
│   │   ├── agent/           # Agent 核心
│   │   │   ├── core.py      # 运行循环、上下文构建与滚动摘要
│   │   │   ├── actions.py   # 待确认动作、执行与自动续跑
│   │   │   ├── tools.py     # Agent 工具与调度
│   │   │   ├── assets.py    # 技能与快捷指令管理、技能包导入
│   │   │   ├── mcp.py       # 外部 MCP 客户端（stdio / Streamable HTTP）
│   │   │   ├── definitions.py # 智能体定义与不可变发布版本
│   │   │   ├── findings.py  # 发现入库、去重与复核
│   │   │   ├── authorization.py # 授权范围与主动探测校验
│   │   │   ├── capabilities.py  # 能力注册与能力组
│   │   │   ├── triggers.py  # 自动触发与 outbox
│   │   │   ├── usage.py     # 用量与预算统计
│   │   │   └── builtin/     # 内置技能（src-skill）
│   │   ├── routes/          # REST 接口
│   │   ├── services/        # 扫描、采集、指纹、监控等服务
│   │   ├── tasks/           # Celery 任务
│   │   ├── toolbox/         # 工具库安装与就绪检查
│   │   ├── tools/           # 浏览器/截图/辅助脚本与二进制
│   │   └── dicts/           # 字典与内置指纹规则
│   ├── icp_query/           # ICP 备案查询服务
│   ├── xingxun-npoc/        # NPOC 扫描插件与规则
│   ├── tests/               # 后端测试（含 Agent 相关测试）
│   ├── config.yaml          # 首次初始化使用的配置模板
│   └── requirements.txt
├── frontend/                # Vue 3 前端
│   ├── src/views/           # Agent 指挥台、智能体运营、态势感知、资产、任务、系统等
│   ├── default.conf         # Nginx 配置（Gzip / 反向代理 / SPA）
│   └── Dockerfile
├── mcp_plugin/              # 平台内置 MCP 服务端协议、适配器与 stdio 桥接
├── updater/                 # 可选更新组件
├── docker-compose.yml       # 服务编排
├── .env.example             # 环境变量示例
├── DEPLOYMENT.md            # 部署细节说明
└── data/                    # 运行时数据（不提交到仓库）
```

---

## 快速开始

### 环境要求

- Linux 服务器（x86_64）
- Docker 与 Docker Compose v2
- 建议配置：2 核 4GB 及以上；`docker-compose.yml` 已为 1 核 4GB 个人服务器设置了保守的 CPU 上限，可在 `.env` 中调整

### 1. 准备代码与配置

```bash
git clone <你的仓库地址>
cd xingxun
cp .env.example .env
chmod 600 .env
```

编辑 `.env`，至少填写以下变量：

| 变量 | 说明 |
| --- | --- |
| `XINGXUN_ADMIN_USERNAME` | 管理员登录用户名，默认 `admin` |
| `XINGXUN_ADMIN_PASSWORD` | 管理员登录密码，请使用强密码 |
| `XINGXUN_MONGO_PASSWORD` | MongoDB 密码 |
| `XINGXUN_RABBITMQ_PASSWORD` | RabbitMQ 密码 |
| `XINGXUN_MONGO_DB` | 数据库名，默认 `xingxun` |
| `XINGXUN_APP_DATA_DIR` | 应用数据目录，默认 `./data/xingxun` |
| `XINGXUN_ENABLE_WEB_UPDATER` | 是否启用高权限 Web 更新组件，默认 `0` |

其余 CPU 配额、节点名与数据目录变量见 `.env.example` 注释。

### 2. 准备 GeoLite2 地理数据库

受 MaxMind 许可限制，仓库不包含 GeoLite2 数据库。请自行下载以下文件并放到 `backend/GeoLite2/`：

```text
backend/GeoLite2/GeoLite2-City.mmdb
backend/GeoLite2/GeoLite2-ASN.mmdb
```

未放置时平台仍可启动，但 IP 归属地与 ASN 信息将为空。目录位置也可在 `data/xingxun/config.yaml` 的 `GEOIP` 中修改。

### 3. 启动

```bash
docker compose config --quiet
docker compose up -d --build
docker compose ps
```

首次构建会拉取依赖并编译后端、前端镜像，耗时取决于网络环境。启动后可查看服务日志：

```bash
docker compose logs --tail=100 xingxun-web xingxun-worker xingxun-agent
```

### 4. 访问与初始化（Agent 优先）

- 前端地址：`http://<服务器地址>:5173`
- 使用 `.env` 中的 `XINGXUN_ADMIN_USERNAME` / `XINGXUN_ADMIN_PASSWORD` 登录，首次登录后建议立即修改密码。
- 默认进入 **Agent 指挥台** → 点击右上角「模型设置」，填写 OpenAI 兼容接口地址、密钥、模型名称、最大上下文长度与最大输出 token。
- 打开「智能体配置」上传或选择 Skill 技能、配置外部 MCP 服务；在「智能体运营」检查智能体定义、能力注册、授权范围，并按需配置「自动触发」。
- 在「工具库」安装缺失工具（nmap、nuclei、massdns 等）；在「系统设置」配置通知渠道与性能并发。
- 回到 Agent 指挥台开始对话，或等待任务结束自动触发分析。

> 公网部署建议在前面增加 HTTPS 反向代理，仅开放必要端口，并限制来源 IP。

### 5. 数据持久化与升级

运行时数据默认保存在 `./data`：

| 目录 | 用途 |
| --- | --- |
| `data/xingxun` | 应用配置、字典、插件、截图、临时文件与 Agent 工作空间 |
| `data/mongodb-xingxun` | MongoDB 数据 |
| `data/rabbitmq-xingxun` | RabbitMQ 数据 |
| `data/icp` | ICP 查询数据与日志 |

升级代码后执行：

```bash
git pull
docker compose up -d --build
```

运行中的 MongoDB / RabbitMQ 目录请放在 Linux 本地文件系统，不要多个实例共用；升级时不要删除 `data/`，也不要使用 `docker compose down -v`。

更多部署细节（数据目录、常用运维命令与升级说明）参见 [DEPLOYMENT.md](DEPLOYMENT.md)。

---

## 使用说明

### 配置 Skill（技能）

1. 打开「Agent 指挥台 → 智能体配置 → 技能」，新建技能或点击「上传技能包」。
2. 技能名称使用小写字母、数字与连字符；描述必填，写清「做什么 + 何时使用」，模型据此决定是否加载。
3. 正文写分析步骤、工具用法、红线与输出格式；关联资源以附属文件打包（`.zip` 含 `SKILL.md` 与 `scripts/`、`references/` 等）。
4. 对话中可用 `/skill:名称` 强制使用，或在「智能体运营 → 定义 → 可用技能」限定某个 Agent 可用的技能范围。

### 配置外部 MCP 服务

1. 打开「Agent 指挥台 → 智能体配置 → MCP」，按页面说明填写 `mcpServers` JSON，可同时配置多个服务。
2. 选择服务点击「测试连接」，确认能发现工具；保存后从下一次提问或新会话生效。
3. 对话中工具显示为 `mcp__服务名__工具名`；可在智能体定义中限定可用服务，或在能力注册中启停 `mcp:服务名`。
4. 不需要的服务可在同一面板选择后删除。

### 智能体定义与自动触发

- **智能体定义**：在「智能体运营 → 智能体定义」新建或编辑，可配置提示词、可用技能、能力组/工具、外部 MCP 与模型参数；保存草稿后点击发布生成不可变版本，运行时固定使用发布版本。
- **发现复核**：在「智能体运营 → 发现复核」按状态、级别、关键词查看 Agent 写入的发现，人工确认、标误报或填写原因。
- **自动触发**：在「智能体运营 → 自动触发」新建规则，选择任务类型并填写提示词模板（可用 `{task_id}`、`{task_name}`、`{target}`），设置最短间隔、单任务次数上限与结果推送；任务结束后自动启动 Agent 分析。
- **授权范围**：在「智能体运营 → 授权范围」维护域名、IP、CIDR、URL 授权、生效/失效时间、请求上限与可用能力，作为主动探测的执行边界。

### Agent 指挥台操作

1. 在「模型设置」完成模型配置后，新建会话或选择已有会话。
2. 直接输入问题；输入 `/` 可选择命令与技能，`/skill:名称` 可强制指定技能。
3. Agent 需要下发任务、创建资产组或计划任务时，会生成「待确认动作」卡片；点击「确认执行」后执行，点击「取消」放弃。确认或取消后 Agent 会自动继续分析。
4. 分析进行中可直接输入新消息并按 Enter 插队，或点击输入框右侧暂停图标停止当前分析；向上翻阅历史时页面不会被强制拉回，点击「回到最新位置 / 回到最新输出」可恢复跟随。
5. 顶部「智能体配置 / 工作空间」可管理技能、提示词、MCP 与当前会话文件；离开页面后再次进入会自动恢复上次会话与未结束的分析。

### 平台内置 MCP 服务端

在「插件管理 → MCP 插件」开启插件并生成独立令牌，按页面给出的 Streamable HTTP 或 stdio 配置接入外部 AI 客户端。该服务仅提供只读数据访问，令牌可随时轮换或关闭。

---

## 配置说明

### 环境变量（`.env`）

用于 Docker Compose 启动、数据库账号、管理员账号与资源配额。缺少关键变量时 Compose 会拒绝启动。`.env` 已被 `.gitignore` 忽略，请勿提交。

### 应用配置（`data/xingxun/config.yaml`）

首次启动时，平台会将 `backend/config.yaml` 复制到 `data/xingxun/config.yaml`，之后以 `data/xingxun/config.yaml` 为准。可在其中配置：

- 域名查询插件（FOFA、Crtsh、RapidDNS、Hunter、Quake、Shodan 等，按需开启并填写自己的密钥）
- 消息推送（钉钉、飞书、企业微信、邮件、Webhook）
- GitHub Token、HTTP 代理
- 禁止扫描 IP 段与禁止域名、字典路径与并发参数

> `backend/config.yaml` 仅作为无密钥模板提交；实际密钥请写入 `data/xingxun/config.yaml` 或「系统设置」页面，不要提交到仓库。

### Agent 配置

在「Agent 指挥台 → 模型设置」中配置，保存在 Mongo 数据库中：

- 接口地址（OpenAI 兼容，通常以 `/v1` 结尾）、密钥、模型名称
- 温度、最大上下文长度、最大输出 token、请求超时
- 用量预算（每日 token 上限、输入/输出单价）
- 长期规则（对所有会话生效，优先级高于默认工作方式）
- 主动执行策略（是否要求主动探测目标命中生效授权范围）

智能体定义、提示词模式、技能、自动触发器、能力注册与授权范围在「智能体运营」页面管理；外部 MCP 服务在「Agent 指挥台 → 智能体配置 → MCP」管理。

---

## 本地开发

### 后端

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m compileall -q app
```

运行后端需要可用的 MongoDB、RabbitMQ 与配置；可使用 `docker compose up -d mongodb rabbitmq` 启动依赖，再按需运行 Web/Worker/Agent 入口脚本。测试可执行：

```bash
python -m pytest tests
```

> 部分测试依赖本地服务或外部网络，请按测试内容准备环境。

### 前端

```bash
cd frontend
pnpm install
pnpm run dev     # 本地开发，默认转发 API 到 http://127.0.0.1:5001
pnpm run build   # 生产构建
```

### 提交前检查

```bash
cd backend && python -m compileall -q app
cd frontend && pnpm run build
```

请确保不提交 `node_modules/`、`dist/`、`__pycache__/`、`.env`、`data/`、日志、截图、GeoIP 数据库等运行或调试产物。

---

## 安全与合规声明

- 本项目仅用于**已获得明确授权**的资产安全测试、漏洞验证与内部安全运营。请勿对未授权目标发起扫描、探测或攻击。
- 主动探测类能力受授权范围约束；平台写操作通过待确认动作经人工确认后执行，命令执行、Skill 脚本与外部 MCP 工具请在明确授权的环境中使用。
- 请自行保管模型 API Key、数据源密钥、MCP 令牌、数据库密码与管理员密码；任何密钥泄露风险由部署方承担。
- 第三方工具、数据源、GeoIP 数据库、Nuclei 模板与 PoC 均受各自许可与使用条款约束，请遵守其规定。
- 公网部署请使用 HTTPS、强密码与访问控制，并定期备份 `data/` 目录。

---

## 联系我

欢迎关注我的公众号，也欢迎加入醒巡引擎交流群~

![23bb0123d7a2b76d62c0a326e15b7b2a](%E5%9B%BE%E7%89%87%E6%96%87%E4%BB%B6/README/assets/23bb0123d7a2b76d62c0a326e15b7b2a.png)

![image-20261217215552430](%E5%9B%BE%E7%89%87%E6%96%87%E4%BB%B6/README/assets/image-20261217215552430.png)

欢迎提些使用体验、功能建议等~

## 致谢与许可

- 感谢 Flask、Vue、Ant Design Vue、Celery、MongoDB、RabbitMQ、Nuclei、nmap、massdns、MaxMind GeoLite2 等开源项目与数据提供方。
- 平台早期任务模型与字典/插件结构参考了开源资产测绘项目 ARL 等社区成果，**特此致谢**；所有扫描行为请遵守目标授权与当地法律法规。
- 本项目采用 [MIT License](LICENSE) 开源，详见仓库根目录的 `LICENSE` 文件；第三方组件、工具、模板与数据源仍遵循各自许可与使用条款。
