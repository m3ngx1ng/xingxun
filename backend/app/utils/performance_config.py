import time

from app.utils.conn import conn_db
from app.utils.resource_control import clamp_int, get_cpu_capacity


PERFORMANCE_SETTINGS = {
    "celery_concurrency": {
        "env": "XINGXUN_CELERY_MAX_CONCURRENCY", "default": 2, "min": 1, "max": 16,
        "label": "扫描任务 Worker 并发", "group": "进程启动参数", "restart": True,
        "cpu_bound": True, "description": "同时执行资产扫描任务的 Celery 进程数。",
    },
    "github_concurrency": {
        "env": "XINGXUN_GITHUB_CONCURRENCY", "default": 1, "min": 1, "max": 4,
        "label": "GitHub 关键字任务并发", "group": "进程启动参数", "restart": True,
        "cpu_bound": True, "description": "GitHub 关键字搜索队列消费者并发数。",
    },
    "query_concurrency": {
        "env": "XINGXUN_QUERY_CONCURRENCY", "default": 1, "min": 1, "max": 2,
        "label": "企业与 ICP 查询并发", "group": "进程启动参数", "restart": True,
        "description": "企业资产和 ICP 查询队列消费者并发数。",
    },
    "threat_concurrency": {
        "env": "XINGXUN_THREAT_CONCURRENCY", "default": 1, "min": 1, "max": 2,
        "label": "威胁雷达任务并发", "group": "进程启动参数", "restart": True,
        "description": "CVE、武器库和黑客动态队列消费者并发数。",
    },
    "web_workers": {
        "env": "XINGXUN_WEB_WORKERS", "default": 1, "min": 1, "max": 4,
        "label": "Web Worker 进程数", "group": "进程启动参数", "restart": True,
        "cpu_bound": True, "description": "Gunicorn Web 进程数量。",
    },
    "web_threads": {
        "env": "XINGXUN_WEB_THREADS", "default": 4, "min": 1, "max": 8,
        "label": "每个 Web Worker 线程数", "group": "进程启动参数", "restart": True,
        "description": "每个 Gunicorn 进程处理请求的线程数。",
    },
    "max_tasks_per_child": {
        "env": "XINGXUN_CELERY_MAX_TASKS_PER_CHILD", "default": 20, "min": 1, "max": 1000,
        "label": "Worker 子进程任务回收数", "group": "进程启动参数", "restart": True,
        "description": "子进程处理指定任务数后重建，用于释放长期任务内存。",
    },
    "max_io_concurrency": {
        "env": "XINGXUN_MAX_IO_CONCURRENCY", "default": 8, "min": 1, "max": 128,
        "label": "通用 I/O 线程上限", "group": "扫描组件参数", "restart": False,
        "description": "站点探测、解析和爬虫等 BaseThread 组件的统一上限。",
    },
    "file_leak_concurrency": {
        "env": "XINGXUN_FILE_LEAK_CONCURRENCY", "default": 6, "min": 1, "max": 32,
        "label": "文件泄露扫描并发", "group": "扫描组件参数", "restart": False,
        "description": "文件泄露扫描的全局GET线程预算；多个站点并行时会自动均分。",
    },
    "file_leak_site_concurrency": {
        "env": "XINGXUN_FILE_LEAK_SITE_CONCURRENCY", "default": 2, "min": 1, "max": 8,
        "label": "文件泄露站点并发", "group": "扫描组件参数", "restart": False,
        "description": "同时处理的站点数量；每站线程数由文件泄露扫描并发自动均分。",
    },
    "file_leak_site_timeout": {
        "env": "XINGXUN_FILE_LEAK_SITE_TIMEOUT", "default": 0, "min": 0, "max": 1800,
        "label": "文件泄露单站超时（秒）", "group": "扫描组件参数", "restart": False,
        "description": "默认0表示不限制并完整扫描；设置30～1800秒会主动停止慢站点，可能减少结果。",
    },
    "domain_info_concurrency": {
        "env": "XINGXUN_DOMAIN_INFO_CONCURRENCY", "default": 15, "min": 1, "max": 64,
        "label": "域名信息构建并发", "group": "站点与域名组件", "restart": False,
        "description": "域名 A/CNAME 记录解析和信息构建线程数。",
    },
    "domain_resolve_concurrency": {
        "env": "XINGXUN_DOMAIN_RESOLVE_CONCURRENCY", "default": 15, "min": 1, "max": 64,
        "label": "域名解析并发", "group": "站点与域名组件", "restart": False,
        "description": "批量解析域名 IP 和 CNAME 的线程数。",
    },
    "http_probe_concurrency": {
        "env": "XINGXUN_HTTP_PROBE_CONCURRENCY", "default": 10, "min": 1, "max": 64,
        "label": "HTTP/HTTPS 探测并发", "group": "站点与域名组件", "restart": False,
        "description": "从域名和端口中探测可用 HTTP 站点的线程数。",
    },
    "http_check_concurrency": {
        "env": "XINGXUN_HTTP_CHECK_CONCURRENCY", "default": 15, "min": 1, "max": 64,
        "label": "HTTP 存活检查并发", "group": "站点与域名组件", "restart": False,
        "description": "批量检查候选 HTTP/HTTPS URL 是否存活的线程数。",
    },
    "site_fetch_concurrency": {
        "env": "XINGXUN_SITE_FETCH_CONCURRENCY", "default": 15, "min": 1, "max": 64,
        "label": "站点信息抓取并发", "group": "站点与域名组件", "restart": False,
        "description": "抓取标题、响应头、正文和站点指纹的线程数。",
    },
    "cert_fetch_concurrency": {
        "env": "XINGXUN_CERT_FETCH_CONCURRENCY", "default": 15, "min": 1, "max": 64,
        "label": "SSL 证书获取并发", "group": "站点与域名组件", "restart": False,
        "description": "批量获取目标 SSL 证书信息的线程数。",
    },
    "page_fetch_concurrency": {
        "env": "XINGXUN_PAGE_FETCH_CONCURRENCY", "default": 6, "min": 1, "max": 32,
        "label": "页面内容抓取并发", "group": "站点与域名组件", "restart": False,
        "description": "爬虫和搜索引擎结果页面的内容抓取线程数。",
    },
    "site_spider_concurrency": {
        "env": "XINGXUN_SITE_SPIDER_CONCURRENCY", "default": 6, "min": 1, "max": 32,
        "label": "站点爬虫并发", "group": "站点与域名组件", "restart": False,
        "description": "同时处理站点入口和链接深度遍历的线程数。",
    },
    "vhost_concurrency": {
        "env": "XINGXUN_VHOST_CONCURRENCY", "default": 8, "min": 1, "max": 32,
        "label": "Host 碰撞并发", "group": "站点与域名组件", "restart": False,
        "description": "对目标 IP 批量尝试 Host 请求头的线程数。",
    },
    "vhost_ip_concurrency": {
        "env": "XINGXUN_VHOST_IP_CONCURRENCY", "default": 3, "min": 1, "max": 8,
        "label": "Host 碰撞目标 IP 并发", "group": "站点与域名组件", "restart": False,
        "description": "同时处理的目标 IP 数量；每个 IP 内部仍受 Host 碰撞并发限制。",
    },
    "web_analyze_concurrency": {
        "env": "XINGXUN_WEB_ANALYZE_CONCURRENCY", "default": 3, "min": 1, "max": 16,
        "label": "Web 技术分析并发", "group": "站点与域名组件", "restart": False,
        "description": "调用Chromium分析站点技术栈的实际并发，不会按CPU隐式调整；1核4GB建议设为1。",
    },
    "dns_plugin_concurrency": {
        "env": "XINGXUN_DNS_PLUGIN_MAX_CONCURRENCY", "default": 8, "min": 1, "max": 32,
        "label": "DNS 查询插件并发", "group": "扫描组件参数", "restart": False,
        "description": "同时执行的第三方 DNS 查询插件数量。",
    },
    "screenshot_concurrency": {
        "env": "XINGXUN_SCREENSHOT_MAX_CONCURRENCY", "default": 2, "min": 1, "max": 8,
        "label": "站点截图并发", "group": "扫描组件参数", "restart": False,
        "description": "Chromium 同时处理的站点截图数量。",
    },
    "npoc_concurrency": {
        "env": "XINGXUN_NPOC_MAX_CONCURRENCY", "default": 4, "min": 1, "max": 16,
        "label": "NPoC 扫描并发", "group": "扫描组件参数", "restart": False,
        "description": "Python PoC 和服务识别任务并发数。",
    },
    "wih_concurrency": {
        "env": "XINGXUN_WIH_CONCURRENCY", "default": 2, "min": 1, "max": 10,
        "label": "WebInfoHunter 并发", "group": "扫描组件参数", "restart": False,
        "description": "WebInfoHunter 扫描并发数。",
    },
    "nuclei_concurrency": {
        "env": "XINGXUN_NUCLEI_CONCURRENCY", "default": 5, "min": 1, "max": 25,
        "label": "Nuclei 模板并发", "group": "扫描组件参数", "restart": False,
        "description": "Nuclei 同时执行的模板数量。",
    },
    "nuclei_bulk_size": {
        "env": "XINGXUN_NUCLEI_BULK_SIZE", "default": 5, "min": 1, "max": 25,
        "label": "Nuclei 主机批量大小", "group": "扫描组件参数", "restart": False,
        "description": "Nuclei 每批并行处理的主机数量。",
    },
    "nuclei_rate_limit": {
        "env": "XINGXUN_NUCLEI_RATE_LIMIT", "default": 50, "min": 1, "max": 1000,
        "label": "Nuclei 每秒请求上限", "group": "速率与批量参数", "restart": False,
        "description": "Nuclei 全局每秒请求数量限制。",
    },
    "nmap_max_hostgroup": {
        "env": "XINGXUN_NMAP_MAX_HOSTGROUP", "default": 8, "min": 1, "max": 64,
        "label": "Nmap 最大主机组", "group": "速率与批量参数", "restart": False,
        "description": "Nmap 单批同时调度的目标主机数量；服务或OS识别时自动限制为4。",
    },
    "nmap_max_parallelism": {
        "env": "XINGXUN_NMAP_MAX_PARALLELISM", "default": 8, "min": 1, "max": 128,
        "label": "Nmap 最大探针并行度", "group": "速率与批量参数", "restart": False,
        "description": "Nmap 端口探针并行度上限；策略值仍需服从此上限，服务或OS识别时自动限制为4。",
    },
    "nmap_max_rate": {
        "env": "XINGXUN_NMAP_MAX_RATE", "default": 150, "min": 1, "max": 5000,
        "label": "Nmap 最大发包速率", "group": "速率与批量参数", "restart": False,
        "description": "普通端口探测的每秒发包上限；服务或OS识别时自动限制为100，全端口扫描限制为80。",
    },
    "syslog_retention_days": {
        "env": "XINGXUN_SYSLOG_RETENTION_DAYS", "default": 30, "min": 1, "max": 3650,
        "label": "页面日志保留天数", "group": "日志与存储参数", "restart": False,
        "effect_label": "即时生效",
        "description": "系统动态、历史系统日志和任务日志在MongoDB中的保留时间；保存后立即更新TTL索引并清理超期日志。",
    },
    "max_domains_per_task": {
        "env": "XINGXUN_MAX_DOMAINS_PER_TASK", "default": 5000, "min": 100, "max": 50000,
        "label": "单任务最大域名数", "group": "任务规模限制", "restart": False,
        "description": "单个任务进入后续端口和站点阶段的最大唯一域名数量。",
    },
    "max_sites_per_task": {
        "env": "XINGXUN_MAX_SITES_PER_TASK", "default": 2000, "min": 50, "max": 20000,
        "label": "单任务最大站点数", "group": "任务规模限制", "restart": False,
        "description": "单个任务执行站点抓取、截图、爬虫和漏洞扫描的最大站点数量。",
    },
    "max_wih_domains_per_task": {
        "env": "XINGXUN_MAX_WIH_DOMAINS_PER_TASK", "default": 500, "min": 10, "max": 5000,
        "label": "WIH 增量域名上限", "group": "任务规模限制", "restart": False,
        "description": "WebInfoHunter 单次发现后允许进入增量 Web 扫描的最大新域名数。",
    },
}

ENV_TO_KEY = {item["env"]: key for key, item in PERFORMANCE_SETTINGS.items()}
_CACHE = {"data": None, "time": 0}
CACHE_SECONDS = 10
PERFORMANCE_CONFIG_VERSION = 2
LEGACY_NMAP_DEFAULTS = {
    "nmap_max_hostgroup": (16, 8),
    "nmap_max_parallelism": (16, 8),
    "nmap_max_rate": (300, 150),
}


def _maximum(spec):
    maximum = spec["max"]
    if spec.get("cpu_bound"):
        maximum = min(maximum, get_cpu_capacity())
    return max(spec["min"], maximum)


def _default_value(spec):
    return clamp_int(spec["default"], spec["default"], spec["min"], _maximum(spec))


def _load_document():
    now = time.time()
    if _CACHE["data"] is not None and now - _CACHE["time"] < CACHE_SECONDS:
        return _CACHE["data"]
    try:
        doc = conn_db("system_config").find_one({"_id": "performance"}) or {}
        if doc.get("config_version", 1) < PERFORMANCE_CONFIG_VERSION:
            doc = dict(doc)
            for key, (legacy_default, safe_default) in LEGACY_NMAP_DEFAULTS.items():
                if doc.get(key) == legacy_default:
                    doc[key] = safe_default
    except Exception:
        doc = {}
    _CACHE["data"] = doc
    _CACHE["time"] = now
    return doc


def clear_performance_cache():
    _CACHE["data"] = None
    _CACHE["time"] = 0


def get_performance_value(key):
    spec = PERFORMANCE_SETTINGS[key]
    default = _default_value(spec)
    return clamp_int(_load_document().get(key), default, spec["min"], _maximum(spec))


def get_performance_value_by_env(env_name, fallback, minimum, maximum):
    key = ENV_TO_KEY.get(env_name)
    if not key:
        return clamp_int(fallback, fallback, minimum, maximum)
    return clamp_int(get_performance_value(key), fallback, minimum, maximum)


def get_performance_settings():
    values = {}
    options = []
    for key, spec in PERFORMANCE_SETTINGS.items():
        default = _default_value(spec)
        value = get_performance_value(key)
        values[key] = value
        options.append({
            "key": key,
            "label": spec["label"],
            "group": spec["group"],
            "description": spec["description"],
            "value": value,
            "default": default,
            "minimum": spec["min"],
            "maximum": _maximum(spec),
            "restart_required": spec["restart"],
            "effect_label": spec.get("effect_label", "新任务生效"),
        })
    return values, options


def update_performance_settings(values):
    normalized = {}
    for key, value in values.items():
        spec = PERFORMANCE_SETTINGS.get(key)
        if not spec or value is None:
            continue
        normalized[key] = clamp_int(value, _default_value(spec), spec["min"], _maximum(spec))
    if normalized:
        normalized["config_version"] = PERFORMANCE_CONFIG_VERSION
        conn_db("system_config").update_one(
            {"_id": "performance"},
            {"$set": normalized},
            upsert=True,
        )
        clear_performance_cache()
    normalized.pop("config_version", None)
    return normalized


def get_performance_config():
    return get_performance_value("celery_concurrency")


def update_performance_config(celery_concurrency):
    return update_performance_settings({
        "celery_concurrency": celery_concurrency,
    }).get("celery_concurrency")


def get_performance_limits():
    return {
        "cpu_capacity": get_cpu_capacity(),
        "max_celery_concurrency": _maximum(PERFORMANCE_SETTINGS["celery_concurrency"]),
    }
