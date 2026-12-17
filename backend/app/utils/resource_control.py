import math
import os
from pathlib import Path


def _to_int(value, default):
    try:
        return int(value)
    except (TypeError, ValueError):
        return int(default)


def clamp_int(value, default, minimum, maximum):
    value = _to_int(value, default)
    return max(minimum, min(value, maximum))


def get_env_int(name, default, minimum=1, maximum=128):
    fallback = clamp_int(default, default, minimum, maximum)
    try:
        from app.utils.performance_config import get_performance_value_by_env
        return get_performance_value_by_env(
            name,
            fallback,
            minimum,
            maximum,
        )
    except Exception:
        return fallback


def _read_text(path):
    try:
        return Path(path).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return ""


def get_cpu_capacity():
    """返回容器实际可用CPU数，同时兼容cgroup v1/v2和CPU亲和性限制。"""
    limits = []

    cpu_count = os.cpu_count()
    if cpu_count:
        limits.append(cpu_count)

    try:
        affinity_count = len(os.sched_getaffinity(0))
        if affinity_count:
            limits.append(affinity_count)
    except (AttributeError, OSError):
        pass

    cpu_max = _read_text("/sys/fs/cgroup/cpu.max")
    if cpu_max:
        parts = cpu_max.split()
        if len(parts) == 2 and parts[0] != "max":
            quota = _to_int(parts[0], 0)
            period = _to_int(parts[1], 0)
            if quota > 0 and period > 0:
                limits.append(max(1, math.ceil(quota / period)))

    for cpu_dir in ("cpu", "cpu,cpuacct"):
        quota = _to_int(
            _read_text("/sys/fs/cgroup/{}/cpu.cfs_quota_us".format(cpu_dir)),
            -1,
        )
        period = _to_int(
            _read_text("/sys/fs/cgroup/{}/cpu.cfs_period_us".format(cpu_dir)),
            -1,
        )
        if quota > 0 and period > 0:
            limits.append(max(1, math.ceil(quota / period)))

    return max(1, min(limits)) if limits else 1


def clamp_concurrency(value, env_name="XINGXUN_MAX_IO_CONCURRENCY",
                      default_limit=8, hard_limit=128):
    limit = get_env_int(env_name, default_limit, 1, hard_limit)
    requested = clamp_int(value, limit, 1, hard_limit)
    return min(requested, limit)


def component_concurrency(value, env_name, default, hard_limit=128):
    """读取组件并发上限，并继续服从通用 I/O 并发限制。"""
    component_limit = get_env_int(env_name, default, 1, hard_limit)
    requested = component_limit if value is None else clamp_int(
        value,
        component_limit,
        1,
        hard_limit,
    )
    return clamp_concurrency(min(requested, component_limit))


def get_celery_max_concurrency():
    return min(16, get_cpu_capacity())


def normalize_celery_concurrency(value):
    return clamp_int(value, 2, 1, get_celery_max_concurrency())


def get_github_concurrency():
    configured = get_env_int("XINGXUN_GITHUB_CONCURRENCY", 1, 1, 4)
    return min(configured, get_cpu_capacity())


def get_web_process_config():
    cpu_capacity = get_cpu_capacity()
    workers = get_env_int("XINGXUN_WEB_WORKERS", 1, 1, min(cpu_capacity, 4))
    threads = get_env_int("XINGXUN_WEB_THREADS", 4, 1, 8)
    return workers, threads
