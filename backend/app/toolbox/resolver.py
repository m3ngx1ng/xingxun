"""工具路径解析：扫描服务与智能体只通过这里取可执行文件与数据目录。

条目来源有两种：仓库内置清单（catalog）与用户在工具库中自行添加的条目
（存在 toolbox_tool 集合，builtin=False）。
"""
import os
import shutil

from app.config import Config
from app.toolbox import catalog

# resolver.py 位于 backend/app/toolbox/，向上三层即 backend 源码根目录。
BACKEND_DIR = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)

COLLECTION = "toolbox_tool"


def root():
    """工具库根目录，位于持久化数据卷内，容器重建不丢失。"""
    custom = os.getenv("XINGXUN_TOOLBOX_ROOT", "").strip()
    if custom:
        return custom
    data_root = os.getenv("XINGXUN_DATA_ROOT", "").strip()
    if data_root:
        return os.path.join(data_root, "toolbox")
    return os.path.join(Config.TMP_PATH, "toolbox")


def install_dir(item):
    return os.path.join(root(), item["name"], item.get("version") or "custom")


def _record(name):
    try:
        from app.utils.conn import conn_db
        return conn_db(COLLECTION).find_one({"name": name})
    except Exception:
        return None


def entry(name):
    """按名称取条目定义：内置清单优先，其次是用户自定义条目。"""
    item = catalog.get(name)
    if item:
        return item
    record = _record(name)
    if record and record.get("builtin") is False:
        return record
    return None


def _local_binary(item):
    """随源码分发的二进制：位于 backend 目录内，缺失可执行权限时补上。"""
    path = os.path.join(BACKEND_DIR, item.get("bin_relpath") or "")
    if not (path and os.path.isfile(path)):
        return None
    if not os.access(path, os.X_OK):
        try:
            os.chmod(path, 0o755)
        except OSError:
            pass
    return path


def _installed_binary(item):
    record = _record(item["name"])
    relpath = item.get("bin_relpath")
    if record and record.get("status") == "ready" and record.get("install_dir") and relpath:
        path = os.path.join(record["install_dir"], relpath)
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    bin_name = item.get("bin_name") or item["name"]
    return shutil.which(bin_name)


def binary(name):
    """返回工具可执行文件绝对路径；未安装返回 None。"""
    item = entry(name)
    if not item:
        return None
    if item.get("install_mode") == "local":
        return _local_binary(item)
    return _installed_binary(item)


def datadir(name):
    """返回工具的数据目录（如 nmap 探测数据、nuclei 模板）；未安装返回 None。"""
    item = entry(name)
    if not item:
        return None
    relpath = item.get("datadir_relpath") or item.get("templates_relpath")
    if not relpath:
        return None
    record = _record(name)
    base = record.get("install_dir") if record else None
    if not base:
        return None
    path = os.path.join(base, relpath)
    return path if os.path.isdir(path) else None


def templates_dir():
    return datadir("nuclei-templates")


def is_installed(name):
    item = entry(name)
    if not item:
        return False
    if item.get("install_mode") == "local":
        return _local_binary(item) is not None
    if item.get("bin_relpath"):
        return binary(name) is not None
    # 无独立可执行文件的资源型条目（如纯模板包）：以安装目录是否落地为准。
    record = _record(name)
    return bool(
        record and record.get("status") == "ready"
        and record.get("install_dir") and os.path.isdir(record["install_dir"])
    )


def missing(names):
    """过滤出未就绪的工具名称，保持传入顺序。"""
    return [name for name in names if not is_installed(name)]
