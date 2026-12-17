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

echo "🚀 正在后台拉起 Celery 任务处理器..."
CONC=$(python3 -c "from app.utils.performance_config import get_performance_config; print(get_performance_config())" 2>/dev/null | tail -n 1)
GITHUB_CONC=$(python3 -c "from app.utils.resource_control import get_github_concurrency; print(get_github_concurrency())" 2>/dev/null | tail -n 1)
MAX_TASKS_PER_CHILD=$(python3 -c "from app.utils.resource_control import get_env_int; print(get_env_int('XINGXUN_CELERY_MAX_TASKS_PER_CHILD', 20, 1, 1000))" 2>/dev/null | tail -n 1)
QUERY_CONC=$(python3 -c "from app.utils.resource_control import get_env_int; print(get_env_int('XINGXUN_QUERY_CONCURRENCY', 1, 1, 2))" 2>/dev/null | tail -n 1)
THREAT_CONC=$(python3 -c "from app.utils.resource_control import get_env_int; print(get_env_int('XINGXUN_THREAT_CONCURRENCY', 1, 1, 2))" 2>/dev/null | tail -n 1)

echo "🛡️ 资源限制：扫描任务并发=${CONC:-1}，查询任务并发=${QUERY_CONC:-1}，GitHub关键字并发=${GITHUB_CONC:-1}，威胁雷达并发=${THREAT_CONC:-1}"

# 扫描进程使用较低CPU调度优先级，避免影响Web和数据库响应。
SCAN_QUEUES=xingxuntask
GITHUB_QUEUES=xingxungithub
nice -n 5 celery -A app.celerytask.celery worker -Q "$SCAN_QUEUES" -n xingxuntask \
    -c "${CONC:-1}" --max-tasks-per-child "$MAX_TASKS_PER_CHILD" -l info &
XINGXUNTASK_PID=$!

nice -n 5 celery -A app.celerytask.celery worker -Q "$GITHUB_QUEUES" -n xingxungithub \
    -c "${GITHUB_CONC:-1}" --max-tasks-per-child "$MAX_TASKS_PER_CHILD" -l info &
GITHUB_PID=$!

nice -n 5 celery -A app.celerytask.celery worker -Q querytask -n querytask \
    -c "${QUERY_CONC:-1}" --max-tasks-per-child "$MAX_TASKS_PER_CHILD" -l info &
QUERY_PID=$!

nice -n 5 celery -A app.celerytask.celery worker -Q threattask -n threattask \
    -c "${THREAT_CONC:-1}" --max-tasks-per-child "$MAX_TASKS_PER_CHILD" -l info &
THREAT_PID=$!

nice -n 10 celery -A app.celerytask.celery beat -l info \
    --schedule "${XINGXUN_DATA_ROOT:-/data/xingxun}/celerybeat-schedule" &
BEAT_PID=$!


echo "🚀 正在拉起醒巡引擎监控任务调度引擎..."
nice -n 10 python3 -m app.scheduler &
SCHEDULER_PID=$!

shutdown() {
    trap - TERM INT
    kill -TERM "$XINGXUNTASK_PID" "$GITHUB_PID" "$QUERY_PID" "$THREAT_PID" "$BEAT_PID" "$SCHEDULER_PID" 2>/dev/null || true
    wait "$XINGXUNTASK_PID" "$GITHUB_PID" "$QUERY_PID" "$THREAT_PID" "$BEAT_PID" "$SCHEDULER_PID" 2>/dev/null || true
}

trap 'shutdown; exit 0' TERM INT

# 任意核心子进程退出，都结束容器并交给 Docker 的重启策略恢复整组进程。
set +e
wait -n "$XINGXUNTASK_PID" "$GITHUB_PID" "$QUERY_PID" "$THREAT_PID" "$BEAT_PID" "$SCHEDULER_PID"
EXIT_CODE=$?
set -e

echo "❌ Worker 核心子进程退出，容器将重启，退出码：$EXIT_CODE"
shutdown
exit "$EXIT_CODE"
