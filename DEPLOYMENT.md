# 醒巡引擎部署

项目使用 Docker Compose 启动。服务器使用项目根目录的 `data` 目录；WSL 本地调试使用单独的 Compose 覆盖文件，让 MongoDB 使用 Docker named volume。

## 数据目录

| 目录 | 用途 |
| --- | --- |
| data/xingxun | 应用配置、字典、插件、截图和临时文件 |
| data/mongodb-xingxun | MongoDB 数据 |
| data/rabbitmq-xingxun | RabbitMQ 队列和节点数据 |
| data/icp | ICP 查询数据和日志 |

WSL 本地调试时，MongoDB 不使用 `data/mongodb-xingxun`，而是使用名为
`xingxun-mongodb-wsl` 和 `xingxun-rabbitmq-wsl` 两个 Docker volume。它们由 Docker 管理，
避免 Windows 挂载盘（`/mnt/*`）不支持 WiredTiger 文件操作或 RabbitMQ Cookie 权限。

首次安装使用新的数据库、消息队列和应用目录，不读取其他目录中的数据。

## 配置

在项目根目录执行：

```bash
cp .env.example .env
chmod 600 .env
```

填写 XINGXUN_MONGO_PASSWORD、XINGXUN_RABBITMQ_PASSWORD 和 XINGXUN_ADMIN_PASSWORD。默认目录和节点配置如下：

```env
XINGXUN_APP_DATA_DIR=./data/xingxun
XINGXUN_MONGODB_DATA_DIR=./data/mongodb-xingxun
XINGXUN_RABBITMQ_DATA_DIR=./data/rabbitmq-xingxun
XINGXUN_RABBITMQ_HOSTNAME=xingxun-rabbitmq
XINGXUN_RABBITMQ_NODENAME=rabbit@xingxun-rabbitmq
```

## 启动

服务器（使用 `data` 目录）：

```bash
docker-compose config --quiet
docker-compose up -d --build
docker-compose ps
docker-compose logs --tail=100 xingxun-web xingxun-worker
```

WSL 本地调试（MongoDB 使用 named volume）：

```bash
docker compose -f docker-compose.yml -f docker-compose.wsl.yml config --quiet
docker compose -f docker-compose.yml -f docker-compose.wsl.yml up -d --build
docker compose -f docker-compose.yml -f docker-compose.wsl.yml ps
docker compose -f docker-compose.yml -f docker-compose.wsl.yml logs --tail=100 mongodb
```

首次使用 WSL 配置时，如果之前的 MongoDB 容器正在运行，先执行：

```bash
docker compose down
docker compose -f docker-compose.yml -f docker-compose.wsl.yml down
```

不需要手工创建这两个 WSL volume，Compose 会自动创建。若要重新初始化本地 MongoDB 和 RabbitMQ，
仅删除对应卷：

```bash
docker volume rm xingxun_xingxun-mongodb-wsl
docker volume rm xingxun_xingxun-rabbitmq-wsl
```

前端默认访问 http://服务器地址:5173。服务器上的 MongoDB 和 RabbitMQ 数据目录必须使用 Linux 本地文件系统，不要让多个实例共用同一目录。

修改源码后再次执行 docker-compose up -d --build；不要使用 down -v 或删除 data。

本地未启动 Docker，容器构建和运行状态需在目标服务器执行上述命令确认。
