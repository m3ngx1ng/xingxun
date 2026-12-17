#!/bin/bash
# 醒巡引擎智能体容器：消费 agenttask 与 tooltask 队列，不与扫描任务抢资源。
# tooltask 负责「工具库」的下载安装，同样放在这里，避免占用扫描 worker 的并发额度。

set -e

echo "🚀 等待数据库和消息队列就绪..."
/code/backend/wait-for-it.sh mongodb:27017 -t 60
/code/backend/wait-for-it.sh rabbitmq:5672 -t 60

cd /code/backend
/code/backend/init_data.sh

# 加载应用配置。
cp "${XINGXUN_DATA_ROOT:-/data/xingxun}/config.yaml" /tmp/config.yaml.tmp
cp -f /tmp/config.yaml.tmp /code/backend/app/config.yaml
rm -f /tmp/config.yaml.tmp

CONC=$(python3 -c "from app.utils.resource_control import get_env_int; print(get_env_int('XINGXUN_AGENT_CONCURRENCY', 1, 1, 4))" 2>/dev/null | tail -n 1)

echo "🤖 智能体运行器启动：并发=${CONC:-1}，队列=agenttask,tooltask"
exec nice -n 5 celery -A app.celerytask.celery worker -Q agenttask,tooltask -n agenttask \
    -c "${CONC:-1}" --max-tasks-per-child 50 -l info
