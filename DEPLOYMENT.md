# 醒巡引擎部署

项目使用 Docker Compose 部署在 Linux 服务器上，所有服务通过 `docker compose` 启动。运行数据默认保存在项目根目录的 `data/` 下。

## 环境要求

- Linux 服务器（x86_64）
- Docker 与 Docker Compose v2（命令为 `docker compose`）
- 建议 2 核 4GB 及以上；1 核 4GB 可使用 `.env.example` 中的保守 CPU 配额
- 构建与首次启动需要能访问容器镜像仓库、系统软件源及 Python/npm 依赖源，或已配置可用的内部镜像源

## 数据目录

| 目录 | 用途 |
| --- | --- |
| `data/xingxun` | 应用配置、字典、插件、截图、临时文件与 Agent 工作空间 |
| `data/mongodb-xingxun` | MongoDB 数据 |
| `data/rabbitmq-xingxun` | RabbitMQ 队列和节点数据 |
| `data/icp` | ICP 查询数据和日志 |

以上目录在首次启动时自动创建并初始化。MongoDB 与 RabbitMQ 的目录必须放在 Linux 本地文件系统上，不要多个实例共用，也不要在服务运行时直接复制这些目录。

## 配置

在项目根目录执行：

```bash
cp .env.example .env
chmod 600 .env
```

填写 `XINGXUN_MONGO_PASSWORD`、`XINGXUN_RABBITMQ_PASSWORD` 和 `XINGXUN_ADMIN_PASSWORD`。如果密码包含 `#`、空格或 `$`，请用单引号包住整个值。

默认目录和节点配置如下：

```env
XINGXUN_APP_DATA_DIR=./data/xingxun
XINGXUN_MONGODB_DATA_DIR=./data/mongodb-xingxun
XINGXUN_RABBITMQ_DATA_DIR=./data/rabbitmq-xingxun
XINGXUN_RABBITMQ_HOSTNAME=xingxun-rabbitmq
XINGXUN_RABBITMQ_NODENAME=rabbit@xingxun-rabbitmq
```

其余 CPU 配额、数据库名与高权限更新开关见 `.env.example` 注释。高权限更新功能默认关闭（`XINGXUN_ENABLE_WEB_UPDATER=0`）。

## 准备 GeoLite2 数据库

受 MaxMind 许可限制，仓库不包含 GeoLite2 数据库。请自行下载并放置：

```text
backend/GeoLite2/GeoLite2-City.mmdb
backend/GeoLite2/GeoLite2-ASN.mmdb
```

未放置时平台仍可启动，但 IP 归属地与 ASN 信息将为空。路径可在 `data/xingxun/config.yaml` 的 `GEOIP` 中调整。

## 启动

```bash
docker compose config --quiet
docker compose up -d --build
docker compose ps
docker compose logs --tail=100 xingxun-web xingxun-worker xingxun-agent
```

首次启动会执行应用数据初始化并创建管理员账号。访问 `http://服务器地址:5173`，使用 `.env` 中的管理员账号密码登录；首次登录后请立即修改密码。

## 验证与常用操作

查看服务状态与日志：

```bash
docker compose ps
docker compose logs -f --tail=100 xingxun-web
docker compose logs -f --tail=100 xingxun-worker
docker compose logs -f --tail=100 xingxun-agent
```

单独重建某个服务（示例：只更新前端）：

```bash
docker compose build xingxun-frontend
docker compose up -d xingxun-frontend
```

停止服务：

```bash
docker compose down
```

## 升级

```bash
git pull
docker compose up -d --build
docker compose ps
```

升级时不要删除 `data/`，也不要使用 `docker compose down -v`。

## 安全建议

- 公网部署时在 5173 端口前增加 HTTPS 反向代理，仅开放必要端口并限制来源 IP。
- 后端 API 仅绑定 `127.0.0.1:5001`，MongoDB 与 RabbitMQ 不对外暴露端口。
- 定期备份 `data/` 目录；备份前尽量先停止写入或暂停相关容器。
- 不要提交 `.env`、`data/`、日志或任何实际密钥。

## 常见问题

- **Compose 拒绝启动**：检查 `.env` 是否存在，且 Mongo、RabbitMQ、管理员密码已填写。
- **镜像构建失败**：检查服务器到容器仓库与依赖源的网络；必要时在 Dockerfile 或构建参数中切换内部镜像源。
- **页面提示工具未安装**：登录后在「工具库」按提示安装 nmap、nuclei、massdns 等依赖工具；缺失时相关扫描任务会被拦截。
- **GeoIP 信息为空**：确认 `backend/GeoLite2/` 下已放置两个 mmdb 文件，且 `data/xingxun/config.yaml` 中 `GEOIP` 路径正确。
