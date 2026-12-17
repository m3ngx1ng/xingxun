import subprocess
import shlex
import random
import string
import psutil
import os
import re
import sys
import hashlib
import ipaddress
from celery.utils.log import get_task_logger
import colorlog
import logging
import threading
import time
import dns.resolver
from tld import get_tld
from datetime import datetime
try:
    from celery import current_task
except ImportError:
    current_task = None

from .conn import http_req, github_http_req, conn_db
from .task_query import build_task_data_query, build_task_scope_data_query
from .http import get_title, get_headers
from .domain import check_domain_black, is_valid_domain, is_in_scope, is_in_scopes, is_valid_fuzz_domain
from .ip import is_vaild_ip_target, not_in_black_ips, get_ip_asn, get_ip_city, get_ip_type
from .xingxun import xingxun_domain, get_asset_domain_by_id
from .time import curr_date, time2date, curr_date_obj
from .url import rm_similar_url, get_hostname, normal_url, same_netloc, verify_cert, url_ext
from .cert import get_cert
from .xingxunupdate import xingxun_update
from .cdn import get_cdn_name_by_cname, get_cdn_name_by_ip
from .device import device_info
from .cron import check_cron, check_cron_interval
from .query_loader import load_query_plugins

_log_context = threading.local()
_LOG_MESSAGE_MAX_LENGTH = 4000
_LOG_TITLE_MAP = {
    "run": "任务阶段",
    "_run": "并发处理",
    "_work": "目标处理",
    "run_task": "任务调度",
    "query": "情报源查询",
    "mass_dns": "域名爆破",
    "domain_write": "域名字典生成",
    "dns_query_plugin": "域名扩展插件",
    "_resolver": "DNS二次解析",
    "_resolve_public_ips": "公网IP解析",
    "set_domain_info_list": "监控域名整理",
    "search_engines": "搜索引擎采集",
    "sync_to_db": "数据保存",
    "run_func": "站点扫描阶段",
    "finger_db_identify": "指纹识别",
    "sigterm_handler": "任务中断",
    "exit_gracefully": "进程退出",
    "http_req": "网络请求",
    "run_forever": "调度服务",
}
_IMPORTANT_LOG_TITLES = {"run_forever"}


def set_log_task_id(task_id):
    _log_context.task_id = str(task_id) if task_id else "global"


def get_log_task_id():
    return getattr(_log_context, "task_id", "global")


def clear_log_task_id():
    if hasattr(_log_context, "task_id"):
        del _log_context.task_id


def _sanitize_log_message(message):
    message = str(message or "")
    patterns = [
        re.compile(
            r"(?i)(authorization\s*[:=]\s*(?:bearer\s+)?)([^\s,;}]+)"
        ),
        re.compile(
            r"(?i)(['\"]?(?:token|password|secret|cookie|api_key|"
            r"access_token)['\"]?\s*[:=]\s*)(['\"]?)([^,\s}\]]+)"
        ),
    ]
    for pattern in patterns:
        message = pattern.sub(lambda match: match.group(1) + "***", message)
    truncated = len(message) > _LOG_MESSAGE_MAX_LENGTH
    if truncated:
        message = message[:_LOG_MESSAGE_MAX_LENGTH] + "……（日志内容已截断）"
    return message, truncated


def format_syslog_item(item):
    """将内部函数名转换为用户可读标题。"""
    if item.get("raw_title"):
        raw_title = item["raw_title"]
        stored_title = item.get("title")
        if not stored_title or stored_title == raw_title:
            item["title"] = _LOG_TITLE_MAP.get(raw_title, raw_title)
    else:
        raw_title = item.get("title") or "系统运行"
        item["raw_title"] = raw_title
        item["title"] = _LOG_TITLE_MAP.get(raw_title, raw_title)
    return item


def get_syslog_title_aliases(value):
    value = str(value or "").strip().lower()
    if not value:
        return []
    return [
        raw_title for raw_title, display_title in _LOG_TITLE_MAP.items()
        if value in raw_title.lower() or value in display_title.lower()
    ]

def load_file(path):
    with open(path, "r+", encoding="utf-8") as f:
        return f.readlines()


def exec_system(cmd, **kwargs):
    cmd = " ".join(cmd)
    timeout = 4 * 60 * 60

    if kwargs.get('timeout'):
        timeout = kwargs['timeout']
        kwargs.pop('timeout')

    completed = subprocess.run(shlex.split(cmd), timeout=timeout, check=False, close_fds=True, **kwargs)

    return completed


def check_output(cmd, **kwargs):
    cmd = " ".join(cmd)
    timeout = 4 * 60 * 60

    if kwargs.get('timeout'):
        timeout = kwargs.pop('timeout')

    if 'stdout' in kwargs:
        raise ValueError('stdout argument not allowed, it will be overridden.')

    output = subprocess.run(shlex.split(cmd), stdout=subprocess.PIPE, timeout=timeout, check=False,
               **kwargs).stdout
    return output


def random_choices(k=6):
    return ''.join(random.choices(string.ascii_lowercase + string.digits, k=k))


def gen_md5(s):
    return hashlib.md5(s.encode()).hexdigest()


class MongoSyslogHandler(logging.Handler):
    _last_emit_error_at = 0

    def emit(self, record):
        try:
            task_id = getattr(record, "task_id", None) or get_log_task_id()
            # 尝试从 celery 运行上下文中提取 task_id
            if task_id == "global" and current_task:
                task_obj = current_task._get_current_object()
                if task_obj and hasattr(task_obj, 'xingxun_task_id'):
                    task_id = task_obj.xingxun_task_id
                elif current_task.request:
                    options = None
                    if current_task.request.args:
                        options = current_task.request.args[0]
                    elif current_task.request.kwargs and "options" in current_task.request.kwargs:
                        options = current_task.request.kwargs["options"]
                        
                    if isinstance(options, dict):
                        if "data" in options:
                            task_id = options["data"].get("task_id") or options["data"].get("job_id", "global")
                        elif "task_id" in options:
                            task_id = options.get("task_id", "global")
                        elif "job_id" in options:
                            task_id = options.get("job_id", "global")

            level = record.levelname.lower()
            if level == 'warn':
                level = 'warning'
            elif level in ['fatal', 'critical']:
                level = 'error'

            raw_title = getattr(record, 'funcName', '系统运行')
            title = getattr(record, "log_title", "") or _LOG_TITLE_MAP.get(
                raw_title, raw_title
            )
            message, truncated = _sanitize_log_message(record.getMessage())

            log_doc = {
                "task_id": task_id,
                "level": level,
                "title": title,
                "raw_title": raw_title,
                "module": getattr(record, "module", ""),
                "message": message,
                "message_truncated": truncated,
                "important": bool(
                    getattr(record, "important", False)
                    or raw_title in _IMPORTANT_LOG_TITLES
                    or level in {"warning", "error"}
                ),
                "category": getattr(
                    record,
                    "log_category",
                    "system" if task_id == "global" else "task",
                ),
                "create_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "created_at": datetime.now(),
            }
            conn_db('syslog').insert_one(log_doc)
        except Exception as exc:
            # 日志存储失败不能拖垮扫描任务；一分钟最多向标准错误报告一次。
            now = time.monotonic()
            if now - self.__class__._last_emit_error_at >= 60:
                self.__class__._last_emit_error_at = now
                print("syslog写入MongoDB失败：{}".format(exc), file=sys.stderr)

def init_logger():
    handler = colorlog.StreamHandler()
    handler.setFormatter(colorlog.ColoredFormatter(
        fmt = '%(log_color)s[%(asctime)s] [%(levelname)s] '
              '[%(threadName)s] [%(filename)s:%(lineno)d] %(message)s', datefmt = "%Y-%m-%d %H:%M:%S"))

    logger = colorlog.getLogger('xingxunv2')

    logger.setLevel(logging.INFO)
    logger.addHandler(handler)
    
    # 💥 添加我们自定义的 MongoDB 拦截器
    mongo_handler = MongoSyslogHandler()
    mongo_handler.setLevel(logging.INFO)
    logger.addHandler(mongo_handler)
    
    logger.propagate = False


def get_logger():
    """
    根据类型创建日志记录器。
    :return: 日志记录器
    """
    if 'celery' in sys.argv[0]: # 内存字符串的物理匹配
        task_logger = get_task_logger(__name__)
        # 确保 task_logger 也挂载了我们的 MongoDB 拦截器
        has_mongo_handler = any(isinstance(h, MongoSyslogHandler) for h in task_logger.handlers)
        if not has_mongo_handler:
            mongo_handler = MongoSyslogHandler()
            mongo_handler.setLevel(logging.INFO)
            task_logger.addHandler(mongo_handler)
        return task_logger

    logger = logging.getLogger('xingxunv2')
    if not logger.handlers:
        init_logger()

    return logger


def _build_dns_resolver():
    """使用与 MassDNS 相同的解析器列表，避免二次校验走不同 DNS。"""
    nameservers = []
    try:
        from app.config import Config
        with open(Config.DNS_SERVER, encoding="utf-8") as resolver_file:
            for line in resolver_file:
                value = line.strip()
                if not value or value.startswith("#"):
                    continue
                try:
                    nameservers.append(str(ipaddress.ip_address(value)))
                except ValueError:
                    continue
    except OSError:
        nameservers = []

    resolver = dns.resolver.Resolver(configure=not nameservers)
    if nameservers:
        resolver.nameservers = nameservers
    resolver.timeout = 2.0
    resolver.lifetime = 5.0
    return resolver


def _resolve_dns(domain, record_type, attempts=2):
    last_error = None
    for _ in range(max(1, attempts)):
        try:
            return list(_build_dns_resolver().resolve(domain, record_type)), None
        except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer) as exc:
            return [], exc
        except Exception as exc:
            last_error = exc
    return [], last_error


def get_ip(domain, log_flag=True, attempts=2):
    domain = domain.strip()
    logger = get_logger()
    ips = []
    answers, error = _resolve_dns(domain, 'A', attempts=attempts)
    for rdata in answers:
        if rdata.address == '0.0.0.1':
            continue
        ips.append(rdata.address)
    if error and log_flag:
        if isinstance(error, dns.resolver.NXDOMAIN):
            logger.info("{} {}".format(domain, error))
        else:
            logger.warning("{} {}".format(domain, error))
    return sorted(set(ips))


def get_cname(domain, log_flag=True, attempts=2):
    logger = get_logger()
    cnames = []
    answers, error = _resolve_dns(domain, 'CNAME', attempts=attempts)
    for rdata in answers:
        cnames.append(str(rdata.target).strip(".").lower())
    if error and log_flag and not isinstance(
        error, (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer)
    ):
        logger.warning("{} {}".format(domain, error))
    return sorted(set(cnames))


def domain_parsed(domain, fail_silently=True):
    """
    将域名拆分为主域名、域名、子域名
    :param domain:
    :param fail_silently:
    :return:
    """
    domain = domain.strip()
    try:
        res = get_tld(domain, fix_protocol=True,  as_object=True)
        item = {
            "subdomain": res.subdomain,
            "domain":res.domain,
            "fld": res.fld
        }
        return item
    except Exception as e:
        if not fail_silently:
            raise e


def get_fld(d):
    """获取域名的主域"""
    res = domain_parsed(d)
    if res:
        return res["fld"]


def gen_filename(site):
    filename = site.replace('://', '_')

    return re.sub(r'[^\w\-_\\. ]', '_', filename)


def build_ret(error, data):
    if isinstance(error, str):
        error = {
            "message": error,
            "code": 999,
        }

    ret = {}
    ret.update(error)
    ret["data"] = data
    msg = error["message"]

    if error["code"] != 200:
        for k in data:
            if k.endswith("id"):
                continue
            if not data[k]:
                continue
            if isinstance(data[k], str):
                msg += " {}:{}".format(k, data[k])

    ret["message"] = msg
    return ret


def kill_child_process(pid):
    logger = get_logger()
    parent = psutil.Process(pid)
    for child in parent.children(recursive=True):
        logger.info("kill child_process {}".format(child))
        child.kill()


def exit_gracefully(signum, frame):
    logger = get_logger()
    logger.info(
        '开始停止任务子进程：signal={}'.format(signum),
        extra={"log_title": "进程退出"},
    )
    pid = os.getpid()
    kill_child_process(pid)
    parent = psutil.Process(pid)
    logger.info("kill self {}".format(parent))
    parent.kill()


def truncate_string(s):
    if len(s) > 30:
        truncated_string = s[:30]
        return truncated_string + "..."
    else:
        return s


def is_valid_exclude_ports(exclude_ports):
    """
    检查 nmap 中的排除端口范围是否合法
    """
    port_pattern = r'(\d+(-\d+)?,?)+'

    match = re.fullmatch(port_pattern, exclude_ports)

    if match:
        parts = exclude_ports.split(',')
        for part in parts:
            if '-' in part:
                start, end = map(int, part.split('-'))
                if start > end or not (0 <= start <= 65535) or not (0 <= end <= 65535):
                    return False
            else:
                if not (0 <= int(part) <= 65535):
                    return False
        return True
    else:
        return False


from .user import (
    SESSION_COOKIE_NAME,
    SESSION_TTL_SECONDS,
    auth,
    change_pass,
    profile_of,
    user_login,
    user_login_header,
    user_logout,
)
from .push import message_push
from .fingerprint import parse_human_rule, transform_rule_map


def clean_task_data(task_id):
    """
    清理指定任务运行过程中产生的各表数据，用于任务无副作用的重新执行
    """
    logger = get_logger()
    logger.info(f"Cleaning existing data for task {task_id}")
    table_list = [
        "cert", "domain", "fileleak", "ip", "service",
        "site", "url", "vuln", "cip", "npoc_service", 
        "wih", "nuclei_result", "stat_finger"
    ]
    for table_name in table_list:
        try:
            conn_db(table_name).delete_many(build_task_data_query(task_id))
        except Exception as e:
            logger.error(f"Error cleaning {table_name} for task {task_id}: {e}")
            
    # 清理遗留的截图文件，防止全量截图模式下撑爆磁盘
    import shutil
    from app.config import Config
    import os
    screenshot_path = os.path.join(Config.SCREENSHOT_DIR, task_id)
    asset_site_exists = conn_db("site").find_one({
        "task_id": task_id,
        "scope_id": {"$nin": [None, ""]},
    }, {"_id": 1})
    if asset_site_exists:
        logger.info(f"保留资产组仍在引用的任务截图: {task_id}")
    elif os.path.exists(screenshot_path):
        try:
            shutil.rmtree(screenshot_path, ignore_errors=True)
        except Exception as e:
            logger.error(f"Error cleaning screenshot dir for task {task_id}: {e}")
