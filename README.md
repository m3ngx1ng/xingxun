# 醒巡引擎（XingXun）

> 资产发现与持续安全监测平台 · 以 Agent 为中心的安全运营工作台

醒巡引擎是一套面向授权安全测试与资产运营场景的一体化平台：从域名、IP、端口、站点、证书、指纹等资产测绘，到漏洞扫描、计划任务、GitHub 威胁监控，再到态势感知与 Agent 自动化分析，形成「资产发现 → 风险识别 → 证据沉淀 → 人工复核」的闭环。

平台采用单账号、个人/团队内部部署优先的设计，所有服务通过 Docker Compose 编排运行，适合在自有服务器上私有化部署。

---

## 核心特性

### Agent 指挥台

- **对话式安全分析**：基于任意 OpenAI 兼容接口的模型，支持多轮对话、工具调用、过程面板展示与 Markdown 结果输出。
- **待确认动作机制**：资产分组、扫描任务、计划任务、GitHub 任务、企业资产查询等写操作先生成待确认动作，人工确认后才真正执行；确认或取消后平台自动通知 Agent 继续下一步。
- **会话体验**：会话与运行状态持久化，离开页面或刷新后可自动接续；支持分析中发送新消息「插队」、暂停当前分析、向上翻阅历史与「回到最新输出」。
- **上下文管理**：按模型上下文长度预算裁剪历史，超出部分自动滚动压缩为会话摘要；支持读屏/工具输出截断与控制。
- **长期规则与技能**：支持用户长期规则注入、标准分析/渗透测试内置提示词、自定义智能体定义、按需加载技能（内置 `src-skill` 渗透测试套路）与强制指定技能（`/skill:名称`）。
- **斜杠命令**：输入框输入 `/` 可弹出命令与技能面板（`/new`、`/stop`、`/skill:<名称>`），支持方向键、回车与 Esc。
- **工作空间与执行**：每个会话拥有独立工作空间，可上传目标清单、编写脚本、执行命令、调用工具库二进制、保存证据和报告；扫描结果与发现可写回平台。
- **发现入库**：Agent 通过 `record_finding` 将确认的问题写入发现库，自动去重、累计复现次数，并聚合到「态势感知」的漏洞统计与趋势中，等待人工复核。
- **能力边界**：系统设置、模型配置、授权范围、能力开关与智能体定义仅允许人工操作，Agent 不暴露对应工具；主动探测受授权范围约束。

### 资产与漏洞

- **资产发现**：域名爆破与解析、子域名与证书收集、IP 与端口扫描、站点抓取与截图、URL 爬虫、文件泄露检测、服务与指纹识别、CDN 识别等。
- **企业资产查询**：ICP 备案查询、企业资产数据源查询（支持风鸟等，可在系统配置中扩展）。
- **漏洞扫描**：PoC 与指纹管理、Nuclei 集成、扫描策略配置、漏洞结果归档与复核。
- **任务与监控**：资产发现任务、站点/IP 监控、计划任务、GitHub 任务与威胁监控。
- **态势感知**：总资产、今日任务与新增资产、漏洞风险统计（含 Nuclei 与 Agent 发现）、风险趋势图、GitHub 监控概览。
- **工具库**：nmap、nuclei、massdns 等外部工具按需安装与健康检查，支持为工具配置代理参数；缺失工具会在页面顶部提示。

### MCP 插件

- 内置只读数据桥接服务，支持 Streamable HTTP 与 stdio 两种连接方式。
- 允许外部 AI 客户端查询任务、资产组、14 类资产结果、日志并分段下载结果/截图/响应体。
- 使用独立 MCP 令牌，可在「插件管理 → MCP 插件」中开启、轮换或关闭。

### 安全与部署

- 单管理员账号登录，支持密码修改、接口令牌与登录限流。
- 后端 API 仅在宿主机 `127.0.0.1:5001` 暴露，MongoDB 与 RabbitMQ 不对外映射端口。
- 前端 Nginx 开启 Gzip 与静态资源长缓存，支持 SPA 路由回退。
- Web、Worker、Agent、MongoDB、RabbitMQ、ICP 查询、前端均为独立容器，可单独重建。

---

## 技术栈

| 层级 | 技术 |
| --- | --- |
| 后端 | Python 3.8、Flask 2.3、Flask-RESTX、Celery 5、PyMongo |
| 消息与存储 | MongoDB 4.0、RabbitMQ 3（Management） |
| 前端 | Vue 3、Vite 5、Ant Design Vue 4、ECharts、markdown-it |
| 网关与部署 | Nginx、Docker Compose |
| 企业查询服务 | 独立 `icp_query` 容器 |
| Agent | OpenAI 兼容接口、平台内置工具集、技能文件、工作空间沙箱、MCP 桥接 |

---

## 架构概览

```mermaid
flowchart LR
    U[浏览器] --> N[Nginx 前端<br/>:5173]
    N --> W[Flask Web<br/>xingxun-web]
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
    U -. MCP 客户端 .-> W
```

- `xingxun-web`：REST API、登录鉴权、Agent 接口与 MCP 服务端。
- `xingxun-worker`：Celery 任务，执行域名/IP/站点/监控/查询等重任务。
- `xingxun-agent`：Agent 运行与续跑任务。
- `xingxun-frontend`：Nginx 提供前端静态资源并反向代理 `/api/`。
- `mongodb` / `rabbitmq`：持久化数据与任务队列。
- `icp_query`：ICP 备案查询独立服务。

---

## 目录结构

```text
xingxun/
├── backend/                 # Flask 后端与任务
│   ├── app/
│   │   ├── agent/           # Agent 核心：对话、工具、动作、技能、工作空间、压缩
│   │   │   └── builtin/     # 内置技能（src-skill）
│   │   ├── routes/          # REST 接口
│   │   ├── services/        # 扫描、采集、指纹、监控等服务
│   │   ├── tasks/           # Celery 任务
│   │   ├── toolbox/         # 工具库安装与就绪检查
│   │   ├── tools/           # 浏览器/截图/辅助脚本与二进制
│   │   └── dicts/           # 字典与内置指纹规则
│   ├── icp_query/           # ICP 备案查询服务
│   ├── xingxun-npoc/        # NPOC 扫描插件与规则
│   ├── tests/               # 后端测试
│   ├── config.yaml          # 首次初始化使用的配置模板
│   └── requirements.txt
├── frontend/                # Vue 3 前端
│   ├── src/views/           # 页面（Agent 指挥台、态势感知、资产、任务、系统等）
│   ├── default.conf         # Nginx 配置（Gzip / 反向代理 / SPA）
│   └── Dockerfile
├── mcp_plugin/              # MCP 协议、适配器与 stdio 桥接
├── updater/                 # 可选更新组件
├── docker-compose.yml       # 服务编排
├── docker-compose.wsl.yml   # WSL 本地调试覆盖配置
├── .env.example             # 环境变量示例
├── DEPLOYMENT.md            # 部署细节说明
└── data/                    # 运行时数据（不提交到仓库）
```

---

## 快速开始

### 环境要求

- Linux 服务器（推荐）或启用 WSL2 的 Windows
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

首次构建会拉取依赖并编译后端、前端镜像，耗时取决于网络环境。启动后可在 `.env` 同目录查看服务日志：

```bash
docker compose logs --tail=100 xingxun-web xingxun-worker xingxun-agent
```

### 4. 访问与初始化

- 前端地址：`http://<服务器地址>:5173`
- 使用 `.env` 中的 `XINGXUN_ADMIN_USERNAME` / `XINGXUN_ADMIN_PASSWORD` 登录，首次登录后建议立即修改密码。
- 进入「Agent 指挥台 → 模型设置」，填写模型接口地址、密钥、模型名称、上下文长度与最大输出 token。
- 进入「工具库」查看缺失工具并按需安装（nmap、nuclei、massdns 等）。
- 在「系统设置」中配置授权范围、通知渠道（钉钉/飞书/企业微信/邮件/Webhook）等；密钥仅保存在运行时数据目录，不要写入代码仓库。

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

更多部署细节（WSL 本地调试、单独重建某个服务等）参见 [DEPLOYMENT.md](DEPLOYMENT.md)。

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

提示词模式、智能体定义、技能、触发器、能力开关与授权范围在「智能体运营」页面管理。

---

## 使用说明

### Agent 指挥台

1. 在「模型设置」完成模型配置后，新建会话或选择已有会话。
2. 直接输入问题；输入 `/` 可选择命令与技能，`/skill:名称` 可强制指定技能。
3. Agent 需要下发任务、创建资产组或计划任务时，会生成「待确认动作」卡片；点击「确认执行」后执行，点击「取消」放弃。确认或取消后 Agent 会自动继续分析。
4. 分析进行中可直接输入新消息并按 Enter 插队，或点击输入框右侧的暂停图标停止当前分析。
5. 顶部「智能体配置 / 工作空间」可管理技能、提示词、MCP 与当前会话文件。

### 态势感知与发现复核

- 态势感知展示总资产、今日任务、漏洞风险统计与近 7 天风险趋势。
- Agent 通过 `record_finding` 写入的发现会进入「智能体运营 → 发现复核」，状态分为新发现、待复核、已确认、误报、重复等；新发现/待复核/已确认会计入态势感知的 Agent 漏洞数与趋势。
- 可在发现复核页人工确认、标记误报或查看证据。

### 外部 AI 客户端接入（MCP）

在「插件管理 → MCP 插件」开启插件并生成独立令牌，按页面给出的 Streamable HTTP 或 stdio 配置接入 AI 客户端。MCP 仅提供只读数据访问，令牌可随时轮换或关闭。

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
- 主动探测类能力受授权范围约束；平台写操作通过待确认动作经人工确认后执行，命令执行与主动探测请在明确授权的环境中使用。
- 请自行保管模型 API Key、数据源密钥、MCP 令牌、数据库密码与管理员密码；任何密钥泄露风险由部署方承担。
- 第三方工具、数据源、GeoIP 数据库、Nuclei 模板与 PoC 均受各自许可与使用条款约束，请遵守其规定。
- 公网部署请使用 HTTPS、强密码与访问控制，并定期备份 `data/` 目录。

---

## 致谢与许可

- 感谢 Flask、Vue、Ant Design Vue、Celery、MongoDB、RabbitMQ、Nuclei、nmap、massdns、MaxMind GeoLite2 等开源项目与数据提供方。
- 平台早期任务模型与字典/插件结构参考了开源资产测绘项目 ARL 等社区成果，**特此致谢**；所有扫描行为请遵守目标授权与当地法律法规。
- 本仓库尚未附带开源协议文件，正式对外开源前请在仓库根目录补充 `LICENSE`（例如 MIT 或 Apache-2.0），并确保第三方组件许可兼容。

