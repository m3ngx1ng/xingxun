#!/bin/bash
# 醒巡引擎容器内后端统一自启脚本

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

echo "🛡️ 正在确保默认管理员账号存在..."
python3 inject_user.py

WEB_CONFIG=$(python3 -c "from app.utils.resource_control import get_web_process_config; print(*get_web_process_config())")
read -r WEB_WORKERS WEB_THREADS <<< "$WEB_CONFIG"

echo "🛡️ Web资源限制：进程=${WEB_WORKERS:-1}，每进程线程=${WEB_THREADS:-4}"
exec gunicorn -b 0.0.0.0:5000 app.main:xingxun_app \
    -w "${WEB_WORKERS:-1}" --threads "${WEB_THREADS:-4}" \
    --worker-class gthread -t 120 --keep-alive 5 \
    --max-requests 1000 --max-requests-jitter 100
