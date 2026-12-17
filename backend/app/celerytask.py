import signal
import time
from bson import ObjectId
from app.config import Config
from celery import Celery, platforms, current_task
from app import utils
from app import tasks as wrap_tasks
from app.modules import CeleryAction, TaskSyncStatus, TaskStatus, CeleryRoutingKey

logger = utils.get_logger()

celery = Celery('task', broker=Config.CELERY_BROKER_URL)

celery.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    broker_transport_options={"max_retries": 3, "interval_start": 0, "interval_step": 0.2, "interval_max": 0.5},
)
platforms.C_FORCE_ROOT = True


@celery.task(queue=CeleryRoutingKey.ASSET_TASK)
def xingxun_task(options):
    # 这里不检验 celery_action， 调用的时候区分
    run_task(options)


def sigterm_handler(signum, frame):
    if not current_task:
        return
    celery_id = current_task.request.id
    routing_key = current_task.request.delivery_info['routing_key']
    logger.warning(
        "任务收到终止信号：signal={}，celery_id={}，queue={}".format(
            signum, celery_id, routing_key
        ),
        extra={"log_title": "任务中断", "important": True},
    )
    # Removed writing TaskStatus.STOP to database so that interrupted tasks remain RUNNING
    # and can be automatically resumed/re-executed when RabbitMQ requeues them.

    utils.exit_gracefully(signum, frame)


def _run_task_impl(options):
    signal.signal(signal.SIGTERM, sigterm_handler)
    action = options.get("celery_action")
    data = options.get("data")
    action_map = {
        CeleryAction.DOMAIN_TASK_SYNC_TASK: domain_task_sync,
        CeleryAction.DOMAIN_EXEC_TASK: domain_exec,
        CeleryAction.IP_EXEC_TASK: ip_exec,
        CeleryAction.DOMAIN_TASK: domain_task,
        CeleryAction.IP_TASK: ip_task,
        CeleryAction.RUN_RISK_CRUISING: run_risk_cruising_task,
        CeleryAction.FOFA_TASK: fofa_task,
        CeleryAction.GITHUB_TASK_TASK: github_task_task,
        CeleryAction.GITHUB_TASK_MONITOR: github_task_monitor,
        CeleryAction.ASSET_SITE_UPDATE: asset_site_update,
        CeleryAction.ADD_ASSET_SITE_TASK: asset_site_add_task,
        CeleryAction.ASSET_WIH_UPDATE: asset_wih_update_task,
    }
    start_time = time.time()
    # 这里监控任务 task_id 和 target 是空的
    logger.info(
        "任务开始：类型={}，名称={}，目标={}".format(
            action, data.get("name") or "-", data.get("target") or data.get("domain") or "-"
        ),
        extra={"log_title": "任务开始", "important": True},
    )
    logger.info("name:{}, target:{}, task_id:{}".format(
        data.get("name"), data.get("target"), data.get("task_id")))
        
    task_id = data.get("task_id")
    if task_id:
        try:
            # 校验任务是否已被人工主动停止或已结束
            item = utils.conn_db('task').find_one({"_id": ObjectId(task_id)})
            if not item:
                item = utils.conn_db('github_task').find_one({"_id": ObjectId(task_id)})
            if not item:
                logger.info(f"Task {task_id} no longer exists, skip stale Celery message")
                return

            if item and item.get("status") in [TaskStatus.STOP, TaskStatus.ERROR, TaskStatus.DONE]:
                # 允许在任务完成后执行的后续操作（如同步资产、更新资产）
                allow_after_done = [
                    CeleryAction.DOMAIN_TASK_SYNC_TASK,
                    CeleryAction.ASSET_SITE_UPDATE,
                    CeleryAction.ASSET_WIH_UPDATE,
                    CeleryAction.ADD_ASSET_SITE_TASK
                ]
                if action not in allow_after_done:
                    logger.info(f"Task {task_id} has been stopped or ended manually, skip execution")
                    return

            if action == CeleryAction.GITHUB_TASK_MONITOR:
                from app.utils.github_task import claim_github_monitor_run
                scheduler_id = data.get("github_scheduler_id")
                manual_run = data.get("manual_run", False)
                if not claim_github_monitor_run(scheduler_id, task_id, manual_run):
                    logger.info(
                        "Github monitor task %s is no longer active, skip stale message",
                        task_id,
                    )
                    utils.conn_db("github_task").update_one(
                        {"_id": ObjectId(task_id)},
                        {"$set": {
                            "status": TaskStatus.STOP,
                            "end_time": utils.curr_date(),
                        }},
                    )
                    return

            delivery_info = getattr(current_task.request, "delivery_info", {}) or {}
            if delivery_info.get("redelivered") and action in [
                CeleryAction.DOMAIN_TASK,
                CeleryAction.IP_TASK,
            ]:
                utils.conn_db("task").update_one(
                    {"_id": ObjectId(task_id)},
                    {
                        "$inc": {"retry_count": 1},
                        "$set": {
                            "retry_from_stage": item.get("last_completed_stage", ""),
                            "last_retry_at": utils.curr_date(),
                        },
                        "$unset": {
                            "stage_results": "",
                            "last_completed_stage": "",
                            "last_completed_at": "",
                        },
                    },
                )
            # 如果任务被系统中断后重试，清除上次产生的残余数据
            if action in [CeleryAction.DOMAIN_TASK, CeleryAction.IP_TASK, CeleryAction.RUN_RISK_CRUISING, CeleryAction.FOFA_TASK]:
                utils.clean_task_data(task_id)
        except Exception as e:
            logger.error(f"Error checking or cleaning task {task_id}: {e}")

    try:
        fun = action_map.get(action)
        if fun:
            fun(data)
        else:
            logger.warning("not found {} action".format(action))
    except Exception as e:
        logger.exception(e)
    else:
        _trigger_agent_on_task_done(action, data)

    elapsed = time.time() - start_time
    logger.info(
        "任务结束：类型={}，耗时={:.2f}秒".format(action, elapsed),
        extra={"log_title": "任务结束", "important": True},
    )


def run_task(options):
    data = options.get("data") or {}
    utils.set_log_task_id(data.get("task_id") or data.get("job_id"))
    try:
        return _run_task_impl(options)
    finally:
        utils.clear_log_task_id()


@celery.task(queue=CeleryRoutingKey.GITHUB_TASK)
def xingxun_github(options):
    # 这里不检验 celery_action， 调用的时候区分
    run_task(options)


def _trigger_agent_on_task_done(action, data):
    """扫描任务结束后投递智能体触发；任何失败都只记录，不影响任务本身。"""
    task_id = (data or {}).get("task_id")
    if not task_id:
        return
    try:
        from app.agent import triggers
        triggers.on_task_finished(task_id, action)
    except Exception:
        logger.exception("智能体触发处理失败：task=%s action=%s", task_id, action)


@celery.task(queue=CeleryRoutingKey.AGENT_TASK)
def agent_run_task(run_id):
    """内置智能体的单次运行；独立队列避免与扫描任务互相阻塞。"""
    from app.agent.runner import execute_run
    utils.set_log_task_id(run_id)
    try:
        execute_run(run_id)
    finally:
        utils.clear_log_task_id()


@celery.task(queue=CeleryRoutingKey.AGENT_TASK)
def agent_trigger_task(outbox_key):
    """智能体自动触发：按发件箱记录创建会话与运行，幂等由记录状态保证。"""
    from app.agent import triggers
    utils.set_log_task_id("agent-trigger-{}".format(outbox_key))
    try:
        triggers.dispatch(outbox_key)
    finally:
        utils.clear_log_task_id()


@celery.task(queue=CeleryRoutingKey.TOOL_TASK)
def toolbox_install_task(name, source_url=None, package_path=None):
    """工具库安装任务：下载与解压耗时较长，单独排队避免占用扫描队列。"""
    from app.toolbox import installer
    utils.set_log_task_id("toolbox-{}".format(name))
    try:
        installer.run_install(name, source_url, package_path)
    finally:
        utils.clear_log_task_id()


@celery.task(queue=CeleryRoutingKey.QUERY_TASK)
def icp_query_task(options):
    from app.tasks.icp import run_icp_task
    utils.set_log_task_id(options.get("task_id"))
    try:
        run_icp_task(options)
    finally:
        utils.clear_log_task_id()


@celery.task(queue=CeleryRoutingKey.QUERY_TASK)
def company_query_task(options):
    from app.tasks.company_query import run_company_query
    utils.set_log_task_id(options.get("task_id"))
    try:
        run_company_query(options)
    finally:
        utils.clear_log_task_id()


@celery.task(queue=CeleryRoutingKey.THREAT_TASK)
def github_threat_task(task_type, lock_token=None):
    from app.tasks.github_threat_monitor import run_threat_intelligence_task

    result = run_threat_intelligence_task(task_type, lock_token)
    if result is False:
        raise RuntimeError("Github 威胁情报任务执行失败: {}".format(task_type))



def domain_exec(options):
    """域名监测任务"""
    scope_id = options.get("scope_id")
    domain = options.get("domain")
    job_id = options.get("job_id")
    monitor_options = options.get("monitor_options")
    name = options.get("name")
    task_id = options.get("task_id")
    manual_run = options.get("manual_run", False)
    wrap_tasks.domain_executors(base_domain=domain, job_id=job_id,
                                scope_id=scope_id, options=monitor_options,
                                name=name, task_id=task_id,
                                manual_run=manual_run)


def domain_task_sync(options):
    """域名同步任务"""
    from app.services.syncAsset import sync_asset
    scope_id = options.get("scope_id")
    task_id = options.get("task_id")
    query = {"_id": ObjectId(task_id)}
    try:
        update = {"$set": {"sync_status": TaskSyncStatus.RUNNING}}
        utils.conn_db('task').update_one(query, update)

        sync_asset(task_id, scope_id, update_flag=False)

        update = {"$set": {"sync_status": TaskSyncStatus.DEFAULT}}
        utils.conn_db('task').update_one(query, update)
    except Exception as e:
        update = {"$set": {"sync_status": TaskSyncStatus.ERROR}}
        utils.conn_db('task').update_one(query, update)
        logger.exception(e)


def domain_task(options):
    """常规域名任务"""
    target = options["target"]
    task_options = options["options"]
    task_id = options["task_id"]
    item = utils.conn_db('task').find_one({"_id": ObjectId(task_id)})
    if not item:
        logger.info("domain_task not found {} {}".format(target, item))
        return
    wrap_tasks.domain_task(target, task_id, task_options)


def ip_task(options):
    """常规IP任务"""
    target = options["target"]
    task_options = options["options"]
    task_id = options["task_id"]
    wrap_tasks.ip_task(target, task_id, task_options)


def run_risk_cruising_task(options):
    task_id = options["task_id"]
    wrap_tasks.run_risk_cruising_task(task_id)


def fofa_task(options):
    task_id = options["task_id"]
    task_options = options["options"]
    target = " ".join(options["fofa_ip"])
    wrap_tasks.ip_task(target, task_id, task_options)


def ip_exec(options):
    """
    IP 监测任务
    """
    scope_id = options.get("scope_id")
    target = options.get("domain")
    job_id = options.get("job_id")
    monitor_options = options.get("monitor_options")
    name = options.get("name")
    task_id = options.get("task_id")
    manual_run = options.get("manual_run", False)
    wrap_tasks.ip_executor(target=target, scope_id=scope_id,
                           task_name=name, job_id=job_id,
                           options=monitor_options, task_id=task_id,
                           manual_run=manual_run)


def github_task_task(options):
    task_id = options["task_id"]
    keyword = options["keyword"]
    wrap_tasks.github_task_task(task_id=task_id, keyword=keyword)


def github_task_monitor(options):
    task_id = options["task_id"]
    keyword = options["keyword"]
    scheduler_id = options["github_scheduler_id"]
    wrap_tasks.github_task_monitor(task_id=task_id, keyword=keyword, scheduler_id=scheduler_id)


def asset_site_update(options):
    task_id = options["task_id"]
    task_options = options["options"]
    scope_id = task_options["scope_id"]
    scheduler_id = task_options["scheduler_id"]
    wrap_tasks.asset_site_update_task(task_id=task_id,
                                      scope_id=scope_id, scheduler_id=scheduler_id)


def asset_wih_update_task(options):
    task_id = options["task_id"]
    task_options = options["options"]
    scope_id = task_options["scope_id"]
    scheduler_id = task_options["scheduler_id"]
    wrap_tasks.asset_wih_update_task(task_id=task_id,
                                     scope_id=scope_id, scheduler_id=scheduler_id)


def asset_site_add_task(options):
    task_id = options["task_id"]
    wrap_tasks.run_add_asset_site_task(task_id)
