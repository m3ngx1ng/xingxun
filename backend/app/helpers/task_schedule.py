import bson
from app import utils
from app.modules import TaskScheduleStatus, TaskTag
from crontab import CronTab
import time

from .policy import get_options_by_policy_id


logger = utils.get_logger()

TERMINAL_TASK_STATUSES = {
    "done", "stop", "error"
}


def task_schedule_has_active_task(item):
    task_ids = item.get("active_task_ids") or []
    object_ids = []
    for task_id in task_ids:
        try:
            object_ids.append(bson.ObjectId(task_id))
        except Exception:
            continue

    if object_ids:
        active = utils.conn_db("task").find_one({
            "_id": {"$in": object_ids},
            "status": {"$nin": list(TERMINAL_TASK_STATUSES)},
        })
        if active:
            return True

    if task_ids:
        utils.conn_db("task_schedule").update_one(
            {"_id": item["_id"]},
            {"$unset": {"active_task_ids": ""}},
        )
    return False


# 计划任务调度
def task_scheduler():
    items = list(utils.conn_db('task_schedule').find())
    for item in items:
        try:
            if item["status"] != TaskScheduleStatus.SCHEDULED:
                continue

            if task_schedule_has_active_task(item):
                logger.info("计划任务仍有扫描在执行，跳过重复下发 %s", item["_id"])
                continue

            task_tag = item["task_tag"]
            should_scheduler_tag = [TaskTag.TASK, TaskTag.RISK_CRUISING]
            if task_tag not in should_scheduler_tag:
                logger.warning("非资产发现任务或风险巡航任务, {} {}", item["task_tag"], str(item["_id"]))
                continue

            if item["schedule_type"] == "recurrent_scan":
                entry = CronTab(item["cron"])
                next_sec = entry.next(default_utc=False)
                if next_sec < 60 and abs(time.time() - item.get("last_run_time", 0)) > 60*3:
                    logger.info("run_recurrent_scan {} {}".format(item["target"], str(item["_id"])))
                    run_recurrent_scan(item)

            elif item["schedule_type"] == "future_scan":
                start_time = item["start_time"]
                if 0 < start_time <= time.time():
                    logger.info("run_future_scan {} {}".format(item["target"], str(item["_id"])))
                    run_future_scan(item)

        except Exception as e:
            logger.exception(e)


# 提交计划任务
def submit_task_schedule(item):
    from .task import submit_risk_cruising
    from .task import submit_task_task
    target = item["target"]
    task_tag = item["task_tag"]
    task_schedule_name = item["name"]
    policy_id = item["policy_id"]
    options = get_options_by_policy_id(policy_id, task_tag=task_tag)

    if not options:
        change_task_schedule_status(item["_id"], TaskScheduleStatus.ERROR)
        raise Exception("not found policy_id {}".format(policy_id))

    name = "定时任务-{}".format(task_schedule_name[:15])

    if item["schedule_type"] == "recurrent_scan":
        run_number = item.get("run_number", 0) + 1
        name = "周期任务-{}-{}".format(task_schedule_name[:15], run_number)

    if task_tag == TaskTag.TASK:
        task_data_list = submit_task_task(target=target, name=name, options=options)
        if not task_data_list:
            raise Exception("not found task_data {}".format(target))
        return task_data_list
    if task_tag == TaskTag.RISK_CRUISING:
        task_data_list = submit_risk_cruising(target=target, name=name, options=options)
        if not task_data_list:
            raise Exception("not found task_data {}".format(target))
        return task_data_list


# 根据cron 生成下一次运行时间
def get_next_run_date(cron):
    entry = CronTab(cron)
    now_time = time.time() + 61
    next_sec = entry.next(now=now_time, default_utc=False)
    return utils.time2date(now_time + next_sec - 60)


# 触发周期任务执行
def run_recurrent_scan(item):
    # 只有任务实际下发成功后，才记录运行时间和次数。
    try:
        task_data_list = submit_task_schedule(item)
    except Exception:
        # 下发失败时推进到下一周期，避免调度循环反复生成错误任务。
        item["next_run_date"] = get_next_run_date(item["cron"])
        item["last_run_time"] = int(time.time())
        utils.conn_db('task_schedule').find_one_and_replace(
            {"_id": item["_id"]},
            item,
        )
        raise

    item["next_run_date"] = get_next_run_date(item["cron"])
    item["run_number"] = item.get("run_number", 0) + 1
    item["last_run_time"] = int(time.time())
    item["last_run_date"] = utils.curr_date()
    item["active_task_ids"] = [
        task["task_id"] for task in task_data_list if task.get("task_id")
    ]

    query = {
        "_id": item["_id"]
    }
    utils.conn_db('task_schedule').find_one_and_replace(query, item)

# 触发定时任务执行
def run_future_scan(item):
    # 只有任务实际下发成功后，才把一次性计划任务标记为完成。
    try:
        task_data_list = submit_task_schedule(item)
    except Exception:
        item["status"] = TaskScheduleStatus.ERROR
        item["next_run_date"] = "-"
        utils.conn_db('task_schedule').find_one_and_replace(
            {"_id": item["_id"]},
            item,
        )
        raise

    query = {
        "_id": item["_id"]
    }
    item["run_number"] = item.get("run_number", 0) + 1
    item["status"] = TaskScheduleStatus.DONE
    item["active_task_ids"] = [
        task["task_id"] for task in task_data_list if task.get("task_id")
    ]
    utils.conn_db('task_schedule').find_one_and_replace(query, item)


# 查找计划任务
def find_task_schedule(_id):
    query = {'_id': bson.ObjectId(_id)}
    item = utils.conn_db('task_schedule').find_one(query)
    return item


# 删除计划任务
def remove_task_schedule(_id):
    query = {'_id': bson.ObjectId(_id)}
    result = utils.conn_db('task_schedule').delete_one(query)
    return result.deleted_count


# 改变计划任务状态
def change_task_schedule_status(_id, status):
    query = {'_id': bson.ObjectId(_id)}
    item = find_task_schedule(_id)
    if not item:
        return

    old_status = item["status"]

    if old_status == TaskScheduleStatus.ERROR:
        return "{} 不可改变状态".format(item["name"])

    if old_status == status:
        return "{} 已经处于 {} ".format(item["name"], status)

    item["status"] = status

    done_status_list = [TaskScheduleStatus.DONE,
                        TaskScheduleStatus.ERROR,
                        TaskScheduleStatus.STOP]

    if status in done_status_list:
        item["next_run_date"] = "-"

    elif status == TaskScheduleStatus.SCHEDULED:
        if item["schedule_type"] == "recurrent_scan":
            item["next_run_date"] = get_next_run_date(item["cron"])

        else:
            item["next_run_date"] = item["start_date"]

    utils.conn_db('task_schedule').find_one_and_replace(query, item)

    return item
