"""工具库接口：依赖工具清单、自定义工具、下载安装、日志与卸载。"""
import os
import re
import time

from flask import request
from flask_restx import Namespace, Resource
from werkzeug.utils import secure_filename

from app import celerytask, utils
from app.toolbox import installer, resolver, store

ns = Namespace('toolbox', description="平台依赖工具库")

logger = utils.get_logger()

# 安装状态超过该时长视为异常残留，允许重新发起安装。
STALE_INSTALL_SECONDS = 900

# 自定义工具标识：用于目录名与 URL，限制为安全字符集。
NAME_PATTERN = re.compile(r'^[a-z0-9][a-z0-9._-]{1,40}$')

UPLOAD_EXTS = (".zip", ".tar.gz", ".tgz", ".tar.bz2", ".tar.xz")

PROXY_MAX_LEN = 300


def _ret(data=None, code=200, message='success'):
    return {'code': code, 'message': message, 'data': data}


def _fail(message, code=400):
    return {'code': code, 'message': message}


def _clean_proxy(value):
    """代理参数由用户自行填写，如 --proxy=http://host:8080；只做长度与换行校验。"""
    text = str(value or '').strip()
    if not text:
        return ''
    if len(text) > PROXY_MAX_LEN:
        raise ValueError("代理参数不能超过 {} 字符".format(PROXY_MAX_LEN))
    if any(char in text for char in ('\n', '\r', '\x00')):
        raise ValueError("代理参数不能包含换行或空字符")
    return text

MAX_UPLOAD_BYTES = int(
    os.getenv("XINGXUN_TOOLBOX_MAX_UPLOAD_MB", "400")
) * 1024 * 1024


def _body():
    value = request.json
    return value if isinstance(value, dict) else {}


def _is_stale(value):
    try:
        return time.time() - utils.date2time(value) > STALE_INSTALL_SECONDS
    except Exception:
        return True


def _busy(name):
    """同一工具同时只允许一个安装任务。"""
    record = store.get(name)
    return record.get('status') == 'installing' and not _is_stale(record.get('updated_at'))


def _enqueue(name, source_url=None, package_path=None):
    try:
        store.begin_install(name, source_url or "")
    except Exception as exc:
        logger.exception("工具库状态写入失败：%s", exc)
        return _fail("工具库状态写入失败，请检查数据库连接", 500)
    try:
        celerytask.toolbox_install_task.delay(name, source_url or None, package_path)
    except Exception:
        logger.exception("工具安装任务入队失败：%s", name)
        store.fail_install(name, "任务入队失败，请检查消息队列服务")
        return _fail("任务入队失败，请检查消息队列服务", 500)
    logger.info("工具库开始安装：%s", name)
    return _ret({'name': name, 'status': 'installing'})


@ns.route('/')
class ToolboxList(Resource):
    @utils.auth
    def get(self):
        """内置工具与自定义工具的清单、安装状态与汇总。"""
        try:
            store.ensure_catalog()
            store.refresh_status()
        except Exception as exc:
            logger.exception("工具库清单初始化失败：%s", exc)
            return _fail("工具库状态读取失败，请检查数据库连接", 500)
        items = store.list_tools()
        return _ret({'items': items, 'summary': store.summary(items)})


@ns.route('/custom')
class ToolboxCustom(Resource):
    @utils.auth
    def post(self):
        """登记一个自定义工具：填下载链接或稍后上传工具包。"""
        body = _body()
        name = str(body.get('name') or '').strip().lower()
        if not NAME_PATTERN.match(name):
            return _fail("工具标识只能使用小写字母、数字、点、下划线、连字符，长度 2-41")

        source_url = str(body.get('source_url') or '').strip()
        if source_url:
            try:
                installer.check_source_url(source_url)
            except installer.InstallError as exc:
                return _fail(str(exc))

        bin_relpath = str(body.get('bin_relpath') or '').strip().lstrip('/')
        if '..' in bin_relpath:
            return _fail("可执行文件路径不合法")

        try:
            proxy_args = _clean_proxy(body.get('proxy_args'))
        except ValueError as exc:
            return _fail(str(exc))

        try:
            store.create_custom(
                name=name,
                display_name=str(body.get('display_name') or '').strip() or name,
                version=str(body.get('version') or '').strip() or "custom",
                source_url=source_url,
                bin_relpath=bin_relpath,
                summary_text=str(body.get('summary') or '').strip(),
                proxy_args=proxy_args,
            )
        except ValueError as exc:
            return _fail(str(exc))
        except Exception as exc:
            logger.exception("自定义工具登记失败：%s", exc)
            return _fail("自定义工具登记失败，请检查数据库连接", 500)
        return _ret({'name': name})


@ns.route('/<string:name>/proxy')
class ToolboxProxy(Resource):
    @utils.auth
    def post(self, name):
        """设置工具的代理参数，执行时自动拼到命令里；空字符串表示清除。"""
        if not resolver.entry(name):
            return _fail("未知工具：{}".format(name))
        try:
            store.ensure_catalog()
            value = _clean_proxy(_body().get('proxy_args'))
            store.set_proxy(name, value)
        except ValueError as exc:
            return _fail(str(exc))
        except Exception as exc:
            logger.exception("工具代理设置保存失败：%s", exc)
            return _fail("代理设置保存失败，请检查数据库连接", 500)
        logger.info("工具库代理参数已更新：%s", name)
        return _ret({'name': name, 'proxy_args': value})


@ns.route('/<string:name>')
class ToolboxItem(Resource):
    @utils.auth
    def get(self, name):
        """单个工具的安装日志与路径，供前端展开查看。"""
        if not resolver.entry(name):
            return _fail("未知工具：{}".format(name))
        records = [row for row in store.list_tools() if row['name'] == name]
        if not records:
            return _fail("未知工具：{}".format(name))
        item = records[0]
        item['log'] = store.get(name).get('log', [])
        return _ret(item)

    @utils.auth
    def delete(self, name):
        """卸载：删除工具目录并恢复为未安装状态；自定义工具同时删除条目。"""
        if not resolver.entry(name):
            return _fail("未知工具：{}".format(name))
        try:
            installer.uninstall(name)
        except installer.InstallError as exc:
            return _fail(str(exc))
        except ValueError as exc:
            return _fail(str(exc))
        except Exception as exc:
            logger.exception("工具卸载失败：%s", name)
            return _fail("卸载失败：{}".format(exc), 500)
        return _ret({'name': name, 'status': 'pending'})


@ns.route('/<string:name>/install')
class ToolboxInstall(Resource):
    @utils.auth
    def post(self, name):
        """触发后台下载安装；返回后前端轮询列表查看进度。"""
        entry = resolver.entry(name)
        if not entry:
            return _fail("未知工具：{}".format(name))
        if entry.get('install_mode') == 'local':
            return _fail("该工具随源码分发，无需下载")
        if not (entry.get('artifacts') or []):
            return _fail("该工具还没有下载地址，请先填写下载链接或上传工具包")
        if _busy(name):
            return _fail("该工具正在安装中，请稍候")

        source_url = str(_body().get('source_url') or '').strip()
        if source_url:
            try:
                installer.check_source_url(source_url)
            except installer.InstallError as exc:
                return _fail(str(exc))
        return _enqueue(name, source_url=source_url)


@ns.route('/<string:name>/upload')
class ToolboxUpload(Resource):
    @utils.auth
    def post(self, name):
        """上传工具包并立即安装（跳过下载，适合内网或私有工具）。"""
        entry = resolver.entry(name)
        if not entry:
            return _fail("未知工具：{}".format(name))
        if entry.get('install_mode') == 'local':
            return _fail("该工具随源码分发，无需上传")
        if _busy(name):
            return _fail("该工具正在安装中，请稍候")

        upload_file = request.files.get('file')
        if not upload_file or not upload_file.filename:
            return _fail("请选择要上传的工具包")

        raw_name = upload_file.filename
        lower = raw_name.lower()
        matched = next((ext for ext in UPLOAD_EXTS if lower.endswith(ext)), None)
        if not matched:
            return _fail("仅支持 zip / tar.gz / tgz / tar.bz2 / tar.xz 格式")
        filename = secure_filename(raw_name) or "package{}".format(matched)

        upload_dir = os.path.join(resolver.root(), name, "_upload")
        try:
            os.makedirs(upload_dir, exist_ok=True)
        except OSError as exc:
            logger.exception("工具包上传目录创建失败：%s", exc)
            return _fail("上传目录不可写，请检查数据卷权限", 500)

        package_path = os.path.join(upload_dir, filename)
        upload_file.save(package_path)
        size = os.path.getsize(package_path)
        if size > MAX_UPLOAD_BYTES:
            os.unlink(package_path)
            return _fail("工具包超过大小上限（{} MB）".format(MAX_UPLOAD_BYTES // (1024 * 1024)))

        logger.info("工具库收到上传工具包：%s（%.1f MB）", filename, size / (1024.0 * 1024.0))
        return _enqueue(name, package_path=package_path)
