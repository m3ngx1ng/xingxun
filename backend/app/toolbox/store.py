"""工具库状态存储：清单落库、自定义条目、安装进度与安装日志。"""
import time

from app import utils
from app.toolbox import catalog, resolver

COLLECTION = "toolbox_tool"
MAX_LOG_LINES = 200
# 安装状态超过该时长视为中断（容器重启、进程被杀），允许用户重新安装。
INSTALL_TIMEOUT_SECONDS = 900

# 内置条目中由代码维护、可覆盖写入数据库的元数据字段。
_META_FIELDS = (
    "display_name", "version", "category", "required", "install_mode",
    "summary", "manual_hint", "needed_by", "bin_relpath", "bin_name",
    "datadir_relpath", "templates_relpath", "verify_args", "artifacts",
)


def _coll():
    return utils.conn_db(COLLECTION)


def _is_stale(value):
    try:
        return time.time() - utils.date2time(value) > INSTALL_TIMEOUT_SECONDS
    except Exception:
        return False


def entries():
    """全部条目：内置清单 + 用户自定义（builtin=False）。"""
    result = list(catalog.TOOL_ENTRIES)
    try:
        for doc in _coll().find({"builtin": False}):
            result.append(doc)
    except Exception:
        pass
    return result


def ensure_catalog():
    """幂等补齐内置条目；已存在的条目只刷新元数据，不覆盖安装状态。"""
    for item in catalog.TOOL_ENTRIES:
        meta = {key: item.get(key) for key in _META_FIELDS}
        meta["builtin"] = True
        doc = _coll().find_one({"name": item["name"]})
        if doc:
            _coll().update_one({"_id": doc["_id"]}, {"$set": meta})
            continue
        meta.update({
            "name": item["name"],
            "source_url": "",
            "status": "ready" if resolver.is_installed(item["name"]) else "pending",
            "install_dir": "",
            "error": "",
            "log": [],
            "updated_at": utils.curr_date(),
        })
        _coll().insert_one(meta)


def refresh_status():
    """以文件系统实际结果为准修正状态，避免数据卷被清理后仍显示“已安装”。"""
    for item in entries():
        name = item["name"]
        doc = _coll().find_one({"name": name})
        if not doc:
            continue
        status = doc.get("status") or "pending"
        if status == "installing":
            if _is_stale(doc.get("updated_at")):
                _coll().update_one({"_id": doc["_id"]}, {"$set": {
                    "status": "error",
                    "error": "安装中断，请重新安装",
                    "updated_at": utils.curr_date(),
                }})
            continue
        installed = resolver.is_installed(name)
        if installed and status != "ready":
            _coll().update_one({"_id": doc["_id"]}, {"$set": {
                "status": "ready", "error": "", "updated_at": utils.curr_date(),
            }})
        elif not installed and status == "ready":
            _coll().update_one({"_id": doc["_id"]}, {"$set": {
                "status": "pending", "install_dir": "", "updated_at": utils.curr_date(),
            }})


def get(name):
    doc = _coll().find_one({"name": name})
    return doc or {}


def list_tools(with_log=False):
    items = []
    for item in entries():
        name = item["name"]
        doc = get(name)
        source = doc or item
        artifacts = item.get("artifacts") or source.get("artifacts") or []
        row = {
            "name": name,
            "display_name": source.get("display_name") or item.get("display_name") or name,
            "version": source.get("version") or item.get("version") or "",
            "category": item.get("category") or source.get("category") or "自定义",
            "required": bool(item.get("required")),
            "builtin": item.get("builtin", True),
            "summary": source.get("summary") or item.get("summary", ""),
            "manual_hint": source.get("manual_hint") or item.get("manual_hint", ""),
            "needed_by": item.get("needed_by") or source.get("needed_by") or [],
            "install_mode": item.get("install_mode") or source.get("install_mode") or "archive",
            "bin_relpath": item.get("bin_relpath") or source.get("bin_relpath") or "",
            "default_url": artifacts[0].get("url", "") if artifacts else "",
            "source_url": doc.get("source_url", ""),
            "status": doc.get("status") or "pending",
            "installed": resolver.is_installed(name),
            "install_dir": doc.get("install_dir", ""),
            "bin_path": resolver.binary(name) or "",
            "proxy_args": doc.get("proxy_args", ""),
            "error": doc.get("error", ""),
            "updated_at": doc.get("updated_at", ""),
        }
        if with_log:
            row["log"] = doc.get("log", [])
        else:
            logs = doc.get("log") or []
            row["last_log"] = logs[-1] if logs else ""
        items.append(row)
    return items


def summary(items=None):
    items = items if items is not None else list_tools()
    missing_required = [
        item["display_name"] for item in items
        if item["required"] and not item["installed"]
    ]
    return {
        "total": len(items),
        "installed": len([item for item in items if item["installed"]]),
        "missing_required": missing_required,
        "ready": not missing_required,
    }


def create_custom(name, display_name, version="custom", source_url="", bin_relpath="", summary_text="",
                  proxy_args=""):
    """新增用户自定义工具条目（仅登记元数据，安装由安装接口触发）。"""
    if catalog.get(name) or _coll().find_one({"name": name}):
        raise ValueError("工具名称已存在：{}".format(name))
    _coll().insert_one({
        "name": name,
        "display_name": display_name,
        "version": version or "custom",
        "category": "自定义",
        "required": False,
        "builtin": False,
        "install_mode": "archive",
        "summary": summary_text or "用户自定义工具",
        "manual_hint": "支持填写下载链接，或直接上传工具压缩包。",
        "needed_by": [],
        "bin_relpath": bin_relpath or "",
        "bin_name": name,
        "verify_args": [],
        "artifacts": [{
            "url": source_url,
            "mode": "archive",
            "strip": 0,
            "target": ".",
        }] if source_url else [],
        "source_url": source_url or "",
        "proxy_args": proxy_args or "",
        "status": "pending",
        "install_dir": "",
        "error": "",
        "log": [],
        "updated_at": utils.curr_date(),
    })


def delete_custom(name):
    """删除用户自定义条目；内置条目不允许删除。"""
    doc = _coll().find_one({"name": name})
    if not doc:
        raise ValueError("工具不存在：{}".format(name))
    if doc.get("builtin") is not False:
        raise ValueError("内置工具不支持删除")
    _coll().delete_one({"_id": doc["_id"]})


def set_proxy(name, proxy_args):
    """设置工具代理参数；内置与自定义工具都允许，空字符串表示清除。"""
    if not _coll().find_one({"name": name}):
        raise ValueError("工具不存在：{}".format(name))
    _coll().update_one({"name": name}, {
        "$set": {"proxy_args": proxy_args or "", "updated_at": utils.curr_date()}
    })


def append_log(name, line):
    text = "{} {}".format(utils.curr_date(), line)
    _coll().update_one({"name": name}, {
        "$push": {"log": {"$each": [text], "$slice": -MAX_LOG_LINES}},
        "$set": {"updated_at": utils.curr_date()},
    })


def begin_install(name, source_url=""):
    _coll().update_one({"name": name}, {
        "$set": {
            "status": "installing",
            "source_url": source_url or "",
            "error": "",
            "log": [],
            "updated_at": utils.curr_date(),
        }
    }, upsert=True)


def finish_install(name, install_dir):
    _coll().update_one({"name": name}, {
        "$set": {
            "status": "ready",
            "install_dir": install_dir,
            "error": "",
            "updated_at": utils.curr_date(),
        }
    })


def fail_install(name, error):
    _coll().update_one({"name": name}, {
        "$set": {
            "status": "error",
            "error": str(error)[:500],
            "updated_at": utils.curr_date(),
        }
    })
    append_log(name, "安装失败：{}".format(error))


def reset(name):
    """卸载：清空安装记录，回到未安装状态。"""
    _coll().update_one({"name": name}, {
        "$set": {
            "status": "pending",
            "install_dir": "",
            "error": "",
            "log": [],
            "updated_at": utils.curr_date(),
        }
    })
