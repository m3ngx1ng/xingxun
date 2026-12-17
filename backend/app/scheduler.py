import sys
import uuid
from bson import ObjectId
from app.utils import conn_db as conn
from app import utils
from app import celerytask
import time
from app.modules import (
    CeleryAction,
    SchedulerStatus,
    AssetScopeType,
    TaskStatus,
    TaskTag,
    TaskType,
)
from app.helpers import task_schedule, asset_site_monitor, asset_wih_monitor
from app.toolbox import readiness

logger = utils.get_logger()

TERMINAL_TASK_STATUSES = [TaskStatus.DONE, TaskStatus.ERROR, TaskStatus.STOP]

domain_monitor_options = {
    'domain_brute': True,
    'domain_brute_type': 'big',
    'alt_dns': False,
    'xingxun_search': True,
    'port_scan_type': 'test',
    'port_scan': True,
    'skip_scan_cdn_ip': True,
    'dns_query_plugin': True,
    'site_identify': False
}

ip_monitor_options = {
    'port_scan_type': 'test',
    'port_scan': True,
    'skip_scan_cdn_ip': True,
    'site_identify': False
}


def add_job(domain, scope_id, options=None, interval=60 * 1, name="", scope_type=AssetScopeType.DOMAIN):
    logger.info("add {} job {} {} {}".format(scope_type, interval, domain, scope_id))
    if options is None:
        if scope_type == AssetScopeType.DOMAIN:
            options = domain_monitor_options
        if scope_type == AssetScopeType.IP:
            options = ip_monitor_options

    # 对IP任务域名监测选项设置为False
    disable_options = {
        "domain_brute": False,
        "alt_dns": False,
        "dns_query_plugin": False,
        "xingxun_search": False
    }

    if scope_type == AssetScopeType.IP:
        options.update(disable_options)

    current_time = int(time.time()) + 30
    item = {
        "domain": domain,
        "scope_id": scope_id,
        "interval": interval,
        "next_run_time": current_time,
        "next_run_date": utils.time2date(current_time),
        "last_run_time": 0,
        "last_run_date": "-",
        "run_number": 0,
        "status": SchedulerStatus.RUNNING,
        "monitor_options": options,
        "name": name,
        "scope_type": scope_type

    }
    conn('scheduler').insert(item)

    return str(item["_id"])


def add_asset_site_monitor_job(scope_id, name, interval=60 * 1):
    current_time = int(time.time()) + 30

    item = {
        "domain": "资产站点更新",
        "scope_id": scope_id,
        "interval": interval,
        "next_run_time": current_time,
        "next_run_date": utils.time2date(current_time),
        "last_run_time": 0,
        "last_run_date": "-",
        "run_number": 0,
        "status": SchedulerStatus.RUNNING,
        "monitor_options": {},
        "name": name,
        "scope_type": "site_update_monitor"
    }
    conn('scheduler').insert(item)

    return str(item["_id"])


def add_asset_wih_monitor_job(scope_id, name, interval=60 * 1):
    current_time = int(time.time()) + 30

    item = {
        "domain": "资产分组 WIH 更新",
        "scope_id": scope_id,
        "interval": interval,
        "next_run_time": current_time,
        "next_run_date": utils.time2date(current_time),
        "last_run_time": 0,
        "last_run_date": "-",
        "run_number": 0,
        "status": SchedulerStatus.RUNNING,
        "monitor_options": {},
        "name": name,
        "scope_type": "wih_update_monitor"
    }
    conn('scheduler').insert(item)

    return str(item["_id"])


def delete_job(job_id):
    stop_job_active_tasks(job_id)
    ret = conn("scheduler").delete_one({"_id": ObjectId(job_id)})
    return ret


def stop_job_active_tasks(job_id):
    """停止指定资产监控已经下发但尚未结束的任务。"""
    query = {
        "status": {"$nin": TERMINAL_TASK_STATUSES},
        "$or": [
            {"options.job_id": job_id},
            {"options.scheduler_id": job_id},
        ],
    }
    tasks = list(conn("task").find(query))
    for task in tasks:
        celery_id = task.get("celery_id")
        if celery_id:
            try:
                celerytask.celery.control.revoke(
                    celery_id,
                    signal="SIGTERM",
                    terminate=True,
                )
            except Exception as exc:
                logger.warning("撤销资产监控子任务失败 %s: %s", celery_id, exc)

    if tasks:
        conn("task").update_many(
            query,
            {"$set": {
                "status": TaskStatus.STOP,
                "end_time": utils.curr_date(),
            }},
        )
    release_job_run(job_id)
    return [str(task["_id"]) for task in tasks]


def remove_scope_target_jobs(scope_id, target):
    """资产范围移除后，同步删除或收缩对应的域名/IP监控。"""
    normalized_target = str(target).lower()
    for item in list(conn("scheduler").find({"scope_id": scope_id})):
        scope_type = item.get("scope_type") or AssetScopeType.DOMAIN
        if scope_type not in (AssetScopeType.DOMAIN, AssetScopeType.IP):
            continue

        targets = str(item.get("domain") or "").split()
        if normalized_target not in {str(value).lower() for value in targets}:
            continue

        job_id = str(item["_id"])
        stop_job_active_tasks(job_id)
        remaining = [
            value for value in targets
            if str(value).lower() != normalized_target
        ]
        if not remaining:
            conn("scheduler").delete_one({"_id": item["_id"]})
            continue

        conn("scheduler").update_one(
            {"_id": item["_id"]},
            {"$set": {"domain": " ".join(remaining)}},
        )


def stop_job(job_id):
    item = find_job(job_id)
    item["next_run_date"] = "-"
    item["next_run_time"] = sys.maxsize
    item["status"] = SchedulerStatus.STOP
    query = {"_id": ObjectId(job_id)}
    ret = conn('scheduler').find_one_and_replace(query, item)
    return ret


def recover_job(job_id):
    current_time = int(time.time()) + 30
    item = find_job(job_id)

    next_run_time = current_time + item["interval"]
    item["next_run_date"] = utils.time2date(next_run_time)
    item["next_run_time"] = next_run_time
    item["status"] = SchedulerStatus.RUNNING
    query = {"_id": ObjectId(job_id)}
    ret = conn('scheduler').find_one_and_replace(query, item)
    return ret


def _clear_stale_job_run(job_id):
    item = find_job(job_id)
    if not item:
        return

    active_task_id = item.get("active_task_id")
    if not active_task_id or active_task_id.startswith("dispatch:"):
        return

    try:
        task = conn("task").find_one({"_id": ObjectId(active_task_id)})
    except Exception:
        task = None

    if not task or task.get("status") in TERMINAL_TASK_STATUSES:
        release_job_run(job_id, active_task_id)


def acquire_job_run(job_id):
    """原子占用一个监控配置，防止手工和周期任务重复下发。"""
    _clear_stale_job_run(job_id)
    lock_token = "dispatch:{}".format(uuid.uuid4().hex)
    query = {
        "_id": ObjectId(job_id),
        "$or": [
            {"active_task_id": {"$exists": False}},
            {"active_task_id": ""},
        ],
    }
    result = conn("scheduler").update_one(
        query,
        {"$set": {"active_task_id": lock_token}},
    )
    if result.modified_count != 1:
        raise RuntimeError("该资产监控已有任务正在执行，请等待任务结束")
    return lock_token


def bind_job_run(job_id, lock_token, task_id):
    result = conn("scheduler").update_one(
        {"_id": ObjectId(job_id), "active_task_id": lock_token},
        {"$set": {"active_task_id": task_id}},
    )
    if result.modified_count != 1:
        raise RuntimeError("资产监控运行锁绑定失败")


def release_job_run(job_id, active_task_id=None):
    if not job_id:
        return
    query = {"_id": ObjectId(job_id)}
    if active_task_id:
        query["active_task_id"] = active_task_id
    conn("scheduler").update_one(query, {"$unset": {"active_task_id": ""}})


def _submit_scheduler_item(item, manual_run=False):
    job_id = str(item["_id"])
    lock_token = acquire_job_run(job_id)
    try:
        scope_type = item.get("scope_type") or AssetScopeType.DOMAIN
        if scope_type == "site_update_monitor":
            task_data = asset_site_monitor.submit_asset_site_monitor_job(
                scope_id=item["scope_id"],
                name=item["name"],
                scheduler_id=job_id,
                scheduler_lock_token=lock_token,
            )
        elif scope_type == "wih_update_monitor":
            task_data = asset_wih_monitor.submit_asset_wih_monitor_job(
                scope_id=item["scope_id"],
                name=item["name"],
                scheduler_id=job_id,
                scheduler_lock_token=lock_token,
            )
        else:
            task_data = submit_job(
                domain=item["domain"],
                job_id=job_id,
                scope_id=item["scope_id"],
                options=item["monitor_options"],
                name=item["name"],
                scope_type=scope_type,
                manual_run=manual_run,
                scheduler_lock_token=lock_token,
            )

        task_id = task_data.get("task_id") if task_data else None
        if not task_id:
            raise RuntimeError("资产监控任务创建失败")
        return task_data
    except Exception:
        release_job_run(job_id)
        raise


def run_job(job_id):
    item = find_job(job_id)
    if not item:
        return False
    return _submit_scheduler_item(item, manual_run=True)


def find_job(job_id):
    query = {"_id": ObjectId(job_id)}
    item = conn('scheduler').find_one(query)
    return item


def all_job():
    items = []
    for item in conn('scheduler').find():
        items.append(item)
    return items


def submit_job(domain, job_id, scope_id, options=None, name="", scope_type=AssetScopeType.DOMAIN,
               manual_run=False, scheduler_lock_token=None):
    if scope_type not in (AssetScopeType.DOMAIN, AssetScopeType.IP):
        raise ValueError("不支持的监控任务类型: {}".format(scope_type))
    monitor_options = domain_monitor_options.copy()
    if scope_type == AssetScopeType.IP:
        monitor_options = ip_monitor_options.copy()

    if options is None:
        options = {}

    monitor_options.update(options)

    # 资产分组的监控任务不经过 helpers/task.submit_task，这里必须单独校验，
    # 否则依赖工具缺失时定时任务会静默跑空。
    readiness.ensure_task_ready(monitor_options)

    task_type = TaskType.DOMAIN if scope_type == AssetScopeType.DOMAIN else TaskType.IP
    task_data_record = {
        "name": name,
        "target": domain,
        "start_time": "-",
        "end_time": "-",
        "status": TaskStatus.WAITING,
        "type": task_type,
        "task_tag": TaskTag.MONITOR,
        "options": {
            **monitor_options,
            "scope_id": scope_id,
            "job_id": job_id,
        },
        "service": [],
        "celery_id": "",
    }
    result = conn("task").insert_one(task_data_record)
    task_id = str(result.inserted_id)

    if scheduler_lock_token:
        try:
            bind_job_run(job_id, scheduler_lock_token, task_id)
        except Exception as exc:
            conn("task").update_one(
                {"_id": result.inserted_id},
                {"$set": {
                    "status": TaskStatus.ERROR,
                    "end_time": utils.curr_date(),
                    "error_msg": str(exc),
                }},
            )
            raise

    task_data = {
        "domain": domain,
        "scope_id": scope_id,
        "job_id": job_id,
        "type": scope_type,
        "monitor_options": monitor_options,
        "name": name,
        "task_id": task_id,
        "manual_run": manual_run,
    }

    action = (
        CeleryAction.DOMAIN_EXEC_TASK
        if scope_type == AssetScopeType.DOMAIN
        else CeleryAction.IP_EXEC_TASK
    )
    task_options = {"celery_action": action, "data": task_data}

    try:
        celery_id = celerytask.xingxun_task.delay(options=task_options)
    except Exception as exc:
        conn("task").update_one(
            {"_id": result.inserted_id},
            {"$set": {
                "status": TaskStatus.ERROR,
                "end_time": utils.curr_date(),
                "error_msg": str(exc),
            }},
        )
        raise

    try:
        conn("task").update_one(
            {"_id": result.inserted_id},
            {"$set": {"celery_id": str(celery_id)}},
        )
    except Exception as exc:
        logger.warning("监控任务已下发，但 Celery ID 回写失败: %s", exc)

    logger.info("submit monitor job {} {} {}".format(celery_id, domain, scope_id))
    return {"task_id": task_id, "celery_id": str(celery_id)}


def update_job_run(job_id):
    curr_time = int(time.time())
    item = find_job(job_id)
    if not item:
        return

    common_update = {
        "last_run_time": curr_time,
        "last_run_date": utils.time2date(curr_time),
    }
    next_run_time = curr_time + item["interval"]
    running_update = dict(common_update)
    running_update.update({
        "next_run_time": next_run_time,
        "next_run_date": utils.time2date(next_run_time),
    })
    result = conn('scheduler').update_one(
        {"_id": item["_id"], "status": SchedulerStatus.RUNNING},
        {"$set": running_update, "$inc": {"run_number": 1}},
    )
    if result.modified_count == 1:
        return

    # 如果任务执行期间被暂停，只记录本次运行，不恢复周期调度。
    stopped_update = dict(common_update)
    stopped_update.update({"next_run_time": sys.maxsize, "next_run_date": "-"})
    conn('scheduler').update_one(
        {"_id": item["_id"], "status": SchedulerStatus.STOP},
        {"$set": stopped_update, "$inc": {"run_number": 1}},
    )


def asset_monitor_scheduler():
    curr_time = int(time.time())
    for item in all_job():
        try:
            if item.get("status") == SchedulerStatus.STOP:
                continue
            if item["next_run_time"] <= curr_time:
                _submit_scheduler_item(item, manual_run=False)

                next_run_time = curr_time + item["interval"]
                conn('scheduler').update_one(
                    {"_id": item["_id"], "status": SchedulerStatus.RUNNING},
                    {"$set": {
                        "next_run_time": next_run_time,
                        "next_run_date": utils.time2date(next_run_time),
                    }},
                )

        except Exception as e:
            logger.exception(e)


def cleanup_zombie_tasks():
    non_running_statuses = [TaskStatus.DONE, TaskStatus.WAITING, TaskStatus.ERROR, TaskStatus.STOP]
    zombie_tasks = conn('task').find({"status": {"$nin": non_running_statuses}})
    count = 0
    
    for task in zombie_tasks:
        task_id = str(task["_id"])
        logger.info(f"Cleanup zombie task: {task_id}, status: {task.get('status')}")
        options = task.get("options", {})
        job_id = options.get("job_id") or options.get("scheduler_id")
        
        # 清理残余数据
        utils.clean_task_data(task_id)
        
        if task.get("task_tag") == "monitor" or job_id:
            if job_id:
                release_job_run(job_id, task_id)

            # 对于监控任务，删除残余记录
            conn('task').delete_one({"_id": task["_id"]})
            
            # 找到对应的 job_id，将其 next_run_time 设置为当前时间
            if job_id:
                logger.info(f"Re-scheduling monitor job: {job_id}")
                conn('scheduler').update_one(
                    {"_id": ObjectId(job_id)},
                    {"$set": {"next_run_time": int(time.time())}}
                )
        else:
            # 普通任务直接报错
            conn('task').update_one({"_id": task["_id"]}, {"$set": {"status": TaskStatus.ERROR}})
            
        count += 1
        
    if count > 0:
        logger.info(f"Cleaned up {count} zombie tasks on startup.")


def run_forever():
    from app.utils.github_task import github_task_scheduler
    logger.info("start scheduler server ")
    
    # 清理上次进程在任务写入前遗留的短暂分发锁。
    conn("scheduler").update_many(
        {"active_task_id": {"$regex": "^dispatch:"}},
        {"$unset": {"active_task_id": "", "active_task_started_at": ""}},
    )
    conn("github_scheduler").update_many(
        {"active_task_id": {"$regex": "^dispatch:"}},
        {"$unset": {"active_task_id": "", "active_task_started_at": ""}},
    )

    # 启动时先清理僵尸任务并恢复
    cleanup_zombie_tasks()
    
    while True:
        # Threat Intelligence (CVE/Tools/Hackers) 独立任务调度
        from app.tasks.github_threat_monitor import threat_intelligence_scheduler
        threat_intelligence_scheduler()

        # 资产监控任务调度
        asset_monitor_scheduler()

        # Github 监控任务调度
        github_task_scheduler()

        # 计划任务调度
        task_schedule.task_scheduler()

        # logger.debug(time.time())
        # sleep 时间不能超过60S，Github 里的任务可能运行不了。
        time.sleep(58)


if __name__ == '__main__':
    run_forever()
