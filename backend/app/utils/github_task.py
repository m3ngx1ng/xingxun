import time
import uuid
from crontab import CronTab
from bson import ObjectId
from pymongo import ReturnDocument
from app.modules import CeleryAction, SchedulerStatus, TaskStatus
from app import celerytask, utils

logger = utils.get_logger()

action_map_collection = {
    CeleryAction.GITHUB_TASK_TASK: "github_task",
    CeleryAction.GITHUB_TASK_MONITOR: "github_task"
}

GITHUB_DONE_STATUSES = [TaskStatus.DONE, TaskStatus.STOP, TaskStatus.ERROR]


def claim_github_monitor_run(scheduler_id, task_id, manual_run=False):
    """周期任务仅在策略启用时领取，手工任务允许暂停策略临时执行。"""
    if not scheduler_id or len(scheduler_id) != 24 or not task_id:
        return False

    try:
        scheduler_object_id = ObjectId(scheduler_id)
    except Exception:
        return False

    query = {
        "_id": scheduler_object_id,
        "$or": [
            {"active_task_id": task_id},
            {"active_task_id": {"$regex": "^dispatch:"}},
        ],
    }
    if not manual_run:
        query["status"] = SchedulerStatus.RUNNING

    item = utils.conn_db("github_scheduler").find_one_and_update(
        query,
        {"$set": {
            "active_task_id": task_id,
            "active_task_started_at": int(time.time()),
        }},
        return_document=ReturnDocument.AFTER,
    )
    return bool(item and item.get("active_task_id") == task_id)


def release_github_scheduler_lock(scheduler_id, task_id):
    if not scheduler_id or len(scheduler_id) != 24 or not task_id:
        return
    utils.conn_db("github_scheduler").update_one(
        {"_id": ObjectId(scheduler_id), "active_task_id": task_id},
        {"$unset": {"active_task_id": "", "active_task_started_at": ""}},
    )


def stop_github_scheduler_tasks(scheduler_id):
    """撤销周期监控已经下发、但尚未结束的子任务。"""
    query = {
        "github_scheduler_id": scheduler_id,
        "status": {"$nin": GITHUB_DONE_STATUSES},
    }
    tasks = list(utils.conn_db("github_task").find(query))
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
                logger.warning("撤销 Github 周期子任务失败 %s: %s", celery_id, exc)

    if tasks:
        utils.conn_db("github_task").update_many(
            query,
            {"$set": {
                "status": TaskStatus.STOP,
                "end_time": utils.curr_date(),
            }},
        )
    return [str(item["_id"]) for item in tasks]


def github_scheduler_has_active_task(item):
    active_task_id = item.get("active_task_id")
    if not active_task_id:
        return False

    if active_task_id.startswith("dispatch:"):
        started_at = item.get("active_task_started_at", 0)
        if time.time() - started_at < 300:
            return True
    else:
        try:
            task = utils.conn_db("github_task").find_one(
                {"_id": ObjectId(active_task_id)},
                {"status": 1},
            )
        except Exception:
            task = None
        if task and task.get("status") not in GITHUB_DONE_STATUSES:
            return True

    utils.conn_db("github_scheduler").update_one(
        {"_id": item["_id"], "active_task_id": active_task_id},
        {"$unset": {"active_task_id": "", "active_task_started_at": ""}},
    )
    return False


def submit_github_task(task_data, action, delay_flag=True):
    if action not in action_map_collection:
        return "Not in action_map"

    collection = action_map_collection[action]
    keyword = task_data["keyword"]
    task_data["celery_id"] = ""
    result = utils.conn_db(collection).insert_one(task_data)
    task_id = str(result.inserted_id)
    task_data.pop("_id", None)
    task_data["task_id"] = task_id
    task_options = {
        "celery_action": action,
        "data": task_data
    }

    try:
        if delay_flag:
            celery_id = celerytask.xingxun_github.delay(options=task_options)
        else:
            celery_id = "fake_celery_id"
            celerytask.xingxun_github(options=task_options)

    except Exception as e:
        utils.conn_db(collection).update_one(
            {"_id": ObjectId(task_id)},
            {"$set": {
                "status": TaskStatus.ERROR,
                "end_time": utils.curr_date(),
                "error_msg": str(e),
            }},
        )
        logger.exception("Github 任务下发失败 %s", keyword)
        return str(e)

    logger.info("target:{} task_id:{} celery_id:{}".format(keyword, task_id, celery_id))
    task_data["celery_id"] = str(celery_id)
    try:
        values = {"$set": {"celery_id": str(celery_id)}}
        utils.conn_db(collection).update_one({"_id": ObjectId(task_id)}, values)
    except Exception as e:
        logger.warning("Github 任务已下发，但 Celery ID 回写失败: %s", e)

    return task_data


def run_github_scheduler_once(scheduler_id):
    """立即执行一次监控策略，不改变原周期计划。"""
    item = find_github_scheduler(scheduler_id)
    if not item:
        return "Github 监控策略不存在"

    if github_scheduler_has_active_task(item):
        return "该 Github 监控策略已有任务在执行或排队"

    dispatch_token = "dispatch:" + uuid.uuid4().hex
    locked = utils.conn_db("github_scheduler").find_one_and_update(
        {
            "_id": item["_id"],
            "$or": [
                {"active_task_id": {"$exists": False}},
                {"active_task_id": ""},
            ],
        },
        {"$set": {
            "active_task_id": dispatch_token,
            "active_task_started_at": int(time.time()),
        }},
        return_document=ReturnDocument.AFTER,
    )
    if not locked:
        return "该 Github 监控策略已有任务在执行或排队"

    task_data = {
        "name": "GitHub监控-" + locked["name"],
        "keyword": locked["keyword"],
        "start_time": "-",
        "end_time": "-",
        "github_scheduler_id": scheduler_id,
        "manual_run": True,
        "status": TaskStatus.WAITING,
    }
    task_data = submit_github_task(
        task_data=task_data,
        action=CeleryAction.GITHUB_TASK_MONITOR,
    )
    if isinstance(task_data, str):
        release_github_scheduler_lock(scheduler_id, dispatch_token)
        return task_data

    utils.conn_db("github_scheduler").update_one(
        {"_id": locked["_id"], "active_task_id": dispatch_token},
        {"$set": {"active_task_id": task_data["task_id"]}},
    )
    return task_data


# Github 监控任务下发
def github_cron_run(item):
    dispatch_token = "dispatch:" + uuid.uuid4().hex
    locked = utils.conn_db("github_scheduler").find_one_and_update(
        {
            "_id": item["_id"],
            "status": SchedulerStatus.RUNNING,
            "$or": [
                {"active_task_id": {"$exists": False}},
                {"active_task_id": ""},
            ],
        },
        {"$set": {
            "active_task_id": dispatch_token,
            "active_task_started_at": int(time.time()),
        }},
        return_document=ReturnDocument.AFTER,
    )
    if not locked:
        logger.info("Github 周期任务仍在运行，跳过重复下发: %s", item["_id"])
        return False

    item = locked
    task_data = {
        "name": "GitHub监控-" + item["name"],
        "keyword": item["keyword"],
        "start_time": "-",
        "end_time": "-",
        "github_scheduler_id": str(item["_id"]),
        "status": TaskStatus.WAITING,
    }
    # 下发周期运行任务
    task_data = submit_github_task(
        task_data=task_data,
        action=CeleryAction.GITHUB_TASK_MONITOR,
    )
    if isinstance(task_data, str):
        logger.error("Github 周期任务下发失败: %s", task_data)
        item["last_run_time"] = int(time.time())
        entry = CronTab(item["cron"])
        now_time = time.time() + 61
        next_sec = entry.next(now=now_time, default_utc=False)
        item["next_run_date"] = utils.time2date(now_time + next_sec - 60)
        utils.conn_db("github_scheduler").update_one(
            {"_id": item["_id"], "active_task_id": dispatch_token},
            {
                "$set": {
                    "last_run_time": item["last_run_time"],
                    "next_run_date": item["next_run_date"],
                },
                "$unset": {
                    "active_task_id": "",
                    "active_task_started_at": "",
                },
            },
        )
        return False

    item["run_number"] = item["run_number"] + 1
    item["last_run_date"] = utils.curr_date()
    item["last_run_time"] = int(time.time())
    entry = CronTab(item["cron"])
    now_time = time.time() + 61
    next_sec = entry.next(now=now_time, default_utc=False)
    item["next_run_date"] = utils.time2date(now_time + next_sec - 60)

    scheduler_db = utils.conn_db("github_scheduler")
    scheduler_db.update_one(
        {"_id": item["_id"], "status": SchedulerStatus.RUNNING},
        {"$set": {
            "run_number": item["run_number"],
            "last_run_date": item["last_run_date"],
            "last_run_time": item["last_run_time"],
            "next_run_date": item["next_run_date"],
        }},
    )
    scheduler_db.update_one(
        {"_id": item["_id"], "active_task_id": dispatch_token},
        {"$set": {"active_task_id": task_data["task_id"]}},
    )
    return True


# Github 监控任务调度，有个循环
def github_task_scheduler():
    items = list(utils.conn_db('github_scheduler').find())
    for item in items:
        try:
            if item["status"] != SchedulerStatus.RUNNING:
                continue

            if github_scheduler_has_active_task(item):
                continue

            entry = CronTab(item["cron"])
            next_sec = entry.next(default_utc=False)
            if next_sec < 60 and abs(time.time() - item["last_run_time"]) > 60*3:
                logger.info("github_cron_run {} {}".format(item["keyword"], str(item["_id"])))
                github_cron_run(item)

        except Exception as e:
            logger.exception(e)


def find_github_scheduler(_id):
    query = {
        "_id": ObjectId(_id)
    }
    item = utils.conn_db('github_scheduler').find_one(query)
    return item


# 删除 Github 监控任务，还有结果和Hash
def delete_github_scheduler(_id):
    if len(_id) != 24:
        return

    query = {"_id": ObjectId(_id)}
    utils.conn_db("github_scheduler").update_one(
        query,
        {
            "$set": {
                "status": SchedulerStatus.STOP,
                "next_run_date": "-",
            },
            "$unset": {
                "active_task_id": "",
                "active_task_started_at": "",
            },
        },
    )

    child_ids = [
        str(item["_id"])
        for item in utils.conn_db("github_task").find(
            {"github_scheduler_id": _id},
            {"_id": 1},
        )
    ]
    stop_github_scheduler_tasks(_id)

    utils.conn_db('github_scheduler').delete_one(query)

    if child_ids:
        utils.conn_db("github_result").delete_many(
            {"github_task_id": {"$in": child_ids}}
        )
        utils.conn_db("github_task").delete_many(
            {"_id": {"$in": [ObjectId(task_id) for task_id in child_ids]}}
        )

    result_query = {
        "github_scheduler_id": _id
    }
    # 删除Github 结果 Hash
    utils.conn_db('github_hash').delete_many(result_query)
    # 删除Github 监控结果
    utils.conn_db('github_monitor_result').delete_many(result_query)


# 恢复 Github 监控任务，只是改变状态
def recover_task(_id):
    if len(_id) != 24:
        return

    item = find_github_scheduler(_id)
    if not item:
        return
    entry = CronTab(item["cron"])
    next_sec = entry.next(default_utc=False)
    utils.conn_db("github_scheduler").update_one(
        {"_id": ObjectId(_id), "status": SchedulerStatus.STOP},
        {
            "$set": {
                "status": SchedulerStatus.RUNNING,
                "next_run_date": utils.time2date(time.time() + next_sec),
            },
            "$unset": {
                "active_task_id": "",
                "active_task_started_at": "",
            },
        },
    )


# 停止Github 监控任务，只是改变状态
def stop_task(_id):
    if len(_id) != 24:
        return

    utils.conn_db("github_scheduler").update_one(
        {"_id": ObjectId(_id), "status": SchedulerStatus.RUNNING},
        {
            "$set": {
                "status": SchedulerStatus.STOP,
                "next_run_date": "-",
            },
            "$unset": {
                "active_task_id": "",
                "active_task_started_at": "",
            },
        },
    )
    stop_github_scheduler_tasks(_id)
