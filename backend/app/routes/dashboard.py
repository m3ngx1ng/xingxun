from flask_restx import Namespace
from app.utils import get_logger, auth, conn_db as conn
from app import utils
from app.modules import ErrorMsg, TaskStatus
from . import XingxunResource
from datetime import datetime, timedelta
import psutil
from bson.objectid import ObjectId
from app.utils.performance_config import get_performance_value
from app.utils.syslog_retention import ensure_syslog_retention
from app.agent import findings as agent_findings

ns = Namespace('dashboard', description="仪表盘接口")
logger = get_logger()

# 智能体发现里计入态势感知的状态：新发现、待复核与已确认；误报与重复不计入。
AGENT_VALID_QUERY = {'status': {'$in': list(agent_findings.OPEN_STATUSES) + [agent_findings.STATUS_CONFIRMED]}}


def unique_count(collection, group_key, query=None):
    pipeline = []
    if query:
        pipeline.append({"$match": query})
    pipeline.extend([
        {"$group": {"_id": group_key}},
        {"$count": "total"},
    ])
    result = list(conn(collection).aggregate(pipeline, allowDiskUse=True))
    return result[0]["total"] if result else 0

# 在模块加载时按系统设置确保 syslog TTL 索引正确。
try:
    ensure_syslog_retention(get_performance_value("syslog_retention_days"))
    conn('syslog').create_index([('task_id', 1), ('_id', -1)], background=True)
    conn('syslog').create_index([('important', 1), ('_id', -1)], background=True)
except Exception as e:
    logger.error("syslog ttl index error: {}".format(e))

@ns.route('/stats')
class DashboardStats(XingxunResource):
    @auth
    def get(self):
        """获取顶部统计卡片数据"""
        # 1. 总站点数量
        total_assets = unique_count('asset_site', "$site")
        
        # 2. 今日执行任务数与今日新增站点
        today_str = datetime.now().strftime("%Y-%m-%d") + " 00:00:00"
        today_tasks = conn('task').count({"start_time": {"$gte": today_str}})
        
        today_start_dt = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
        today_start_oid = ObjectId.from_datetime(today_start_dt)
        today_new_assets = unique_count(
            'asset_site', "$site", {"_id": {"$gte": today_start_oid}}
        )
        
        # 3. 漏洞分类统计 (拆分 XINGXUN 和 Nuclei)
        xingxun_total = unique_count('vuln', {"target": "$target", "name": "$vul_name"})
        nuclei_key = {"target": "$target", "template": "$template_id"}
        nuclei_critical = unique_count('nuclei_result', nuclei_key, {"vuln_severity": "critical"})
        nuclei_high = unique_count('nuclei_result', nuclei_key, {"vuln_severity": "high"})
        nuclei_medium = unique_count('nuclei_result', nuclei_key, {"vuln_severity": "medium"})
        nuclei_low = unique_count('nuclei_result', nuclei_key, {"vuln_severity": "low"})

        # 3.1 智能体发现（渗透测试/漏洞挖掘产出的漏洞），计入态势感知
        agent_total = conn('agent_finding').count_documents(AGENT_VALID_QUERY)
        agent_critical = conn('agent_finding').count_documents(
            dict(AGENT_VALID_QUERY, severity='critical'))
        agent_high = conn('agent_finding').count_documents(
            dict(AGENT_VALID_QUERY, severity='high'))
        
        # 4. GitHub 监控数
        github_monitors = conn('github_scheduler').count_documents({})
        
        data = {
            "total_assets": total_assets,
            "today_tasks": today_tasks,
            "today_new_assets": today_new_assets,
            "vuln": {
                "xingxun_total": xingxun_total,
                "nuclei_critical": nuclei_critical,
                "nuclei_high": nuclei_high,
                "nuclei_medium": nuclei_medium,
                "nuclei_low": nuclei_low,
                "agent_total": agent_total,
                "agent_critical": agent_critical,
                "agent_high": agent_high
            },
            "github_monitors": github_monitors
        }
        return utils.build_ret(ErrorMsg.Success, data)

@ns.route('/trend')
class DashboardTrend(XingxunResource):
    @auth
    def get(self):
        """获取最近7天风险趋势"""
        days = []
        assets = []
        vulns = []
        
        for i in range(6, -1, -1):
            target_date = datetime.now().astimezone() - timedelta(days=i)
            day_str = target_date.strftime("%m-%d")
            start_dt = target_date.replace(hour=0, minute=0, second=0, microsecond=0)
            end_dt = target_date.replace(hour=23, minute=59, second=59, microsecond=999999)
            
            # 当日新增站点和漏洞
            start_oid = ObjectId.from_datetime(start_dt)
            end_oid = ObjectId.from_datetime(end_dt)
            c_assets = unique_count(
                'asset_site', "$site", {"_id": {"$gte": start_oid, "$lte": end_oid}}
            )
            start_dt_str = start_dt.strftime("%Y-%m-%d %H:%M:%S")
            end_dt_str = end_dt.strftime("%Y-%m-%d %H:%M:%S")
            date_query = {"save_date": {"$gte": start_dt_str, "$lte": end_dt_str}}
            c_vulns = unique_count(
                'vuln', {"target": "$target", "name": "$vul_name"}, date_query
            ) + unique_count(
                'nuclei_result',
                {"target": "$target", "template": "$template_id"},
                date_query,
            )
            # 智能体当日新发现也计入风险趋势；agent_finding 用 created_at 记录时间。
            agent_date_query = {
                "created_at": {"$gte": start_dt_str, "$lte": end_dt_str},
                "status": AGENT_VALID_QUERY["status"],
            }
            c_vulns += conn('agent_finding').count_documents(agent_date_query)
            
            days.append(day_str)
            assets.append(c_assets)
            vulns.append(c_vulns)
            
        data = {
            "days": days,
            "assets": assets,
            "vulns": vulns
        }
        return utils.build_ret(ErrorMsg.Success, data)

@ns.route('/logs')
class DashboardLogs(XingxunResource):
    @auth
    def get(self):
        """获取系统最新动态"""
        # 仪表盘只展示重要事件与异常，普通扫描过程留在任务日志中。
        # created_at 仅用于 MongoDB TTL 清理，它是 datetime 对象，
        # 不应直接返回给 JSON 响应。页面展示使用 create_time。
        query = {
            '$or': [
                {'important': True},
                {'level': {'$in': ['warning', 'error']}},
            ]
        }
        cursor = conn('syslog').find(
            query, {"_id": 0, "created_at": 0}
        ).sort("_id", -1).limit(10)
        logs = list(cursor)
        for item in logs:
            utils.format_syslog_item(item)
            if isinstance(item.get("create_time"), datetime):
                item["create_time"] = item["create_time"].strftime("%Y-%m-%d %H:%M:%S")
        
        # 如果表是空的，预置一条启动日志方便前端展示
        if not logs:
            logs = [{
                "level": "info",
                "title": "系统启动",
                "message": "醒巡引擎启动成功，日志系统已初始化。",
                "create_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            }]
            
        return utils.build_ret(ErrorMsg.Success, {"logs": logs})

@ns.route('/sysinfo')
class DashboardSysInfo(XingxunResource):
    @auth
    def get(self):
        """获取系统信息 (CPU, 内存, 任务队列)"""
        # 1. CPU, Memory, Disk
        cpu_percent = psutil.cpu_percent(interval=0.5)
        mem = psutil.virtual_memory()
        mem_percent = mem.percent
        disk = psutil.disk_usage('/')
        disk_percent = disk.percent
        
        # 2. Background Tasks (task & github_task)
        # 只要不是 waiting, done, error, stop，统统算作正在运行
        non_running_statuses = [TaskStatus.DONE, TaskStatus.WAITING, TaskStatus.ERROR, TaskStatus.STOP]
        running_tasks = conn('task').count({"status": {"$nin": non_running_statuses}})
        waiting_tasks = conn('task').count({"status": TaskStatus.WAITING})
        
        # Also check github tasks
        running_tasks += conn('github_task').count({"status": {"$nin": non_running_statuses}})
        waiting_tasks += conn('github_task').count({"status": TaskStatus.WAITING})

        # Also check icp tasks
        running_tasks += conn('icp_task').count({"status": {"$nin": non_running_statuses}})
        waiting_tasks += conn('icp_task').count({"status": TaskStatus.WAITING})
        
        data = {
            "cpu_percent": cpu_percent,
            "mem_percent": mem_percent,
            "disk_percent": disk_percent,
            "tasks": {
                "running": running_tasks,
                "waiting": waiting_tasks
            }
        }
        return utils.build_ret(ErrorMsg.Success, data)
