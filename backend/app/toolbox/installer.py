"""工具库安装器：下载、校验来源、解压落盘、可执行性校验。

只做“下载 + 解压 + 校验”，不执行安装脚本，避免容器内任意代码执行。
"""
import os
import platform
import shutil
import subprocess
import tarfile
import zipfile
from urllib.parse import urlparse

import requests

from app import utils
from app.config import Config
from app.toolbox import resolver, store

logger = utils.get_logger()

MAX_DOWNLOAD_BYTES = int(
    os.getenv("XINGXUN_TOOLBOX_MAX_DOWNLOAD_MB", "400")
) * 1024 * 1024

DEFAULT_ALLOWED_HOSTS = (
    "gh-proxy.com,github.com,raw.githubusercontent.com,codeload.github.com,"
    "objects.githubusercontent.com,nmap.org,deb.debian.org"
)

ALLOWED_HOSTS = tuple(
    host.strip().lower()
    for host in os.getenv(
        "XINGXUN_TOOLBOX_ALLOWED_HOSTS", DEFAULT_ALLOWED_HOSTS
    ).split(",")
    if host.strip()
)

ARCH_ALIASES = {
    "x86_64": "amd64",
    "amd64": "amd64",
    "aarch64": "arm64",
    "arm64": "arm64",
}


class InstallError(Exception):
    pass


def check_source_url(url):
    """校验自定义下载地址：必须 https 且域名在白名单内，防止内网探测。"""
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise InstallError("下载地址必须是 https")
    host = (parsed.hostname or "").lower()
    if not host:
        raise InstallError("下载地址缺少域名")
    for allowed in ALLOWED_HOSTS:
        if host == allowed or host.endswith("." + allowed):
            return
    raise InstallError(
        "下载地址域名不在白名单内：{}；如需放行请设置环境变量 "
        "XINGXUN_TOOLBOX_ALLOWED_HOSTS".format(host)
    )


def _arch():
    machine = platform.machine().lower()
    return ARCH_ALIASES.get(machine, machine)


def _check_arch(artifact):
    required = artifact.get("arch")
    if not required:
        return
    current = _arch()
    if current != required:
        raise InstallError(
            "工具包仅提供 {} 版本，当前环境为 {}".format(required, current or "未知")
        )


def _proxies():
    proxy_url = (Config.PROXY_URL or "").strip()
    if not proxy_url:
        return None
    return {"http": proxy_url, "https": proxy_url}


def _download(url, dest, log):
    check_source_url(url)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp_path = dest + ".part"
    log("开始下载 {}".format(url))
    total = 0
    try:
        with requests.get(
            url,
            stream=True,
            timeout=(10.1, 300),
            verify=False,
            proxies=_proxies(),
            allow_redirects=True,
        ) as response:
            if response.status_code != 200:
                raise InstallError("下载失败：HTTP {}".format(response.status_code))
            with open(tmp_path, "wb") as handle:
                for chunk in response.iter_content(256 * 1024):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > MAX_DOWNLOAD_BYTES:
                        raise InstallError(
                            "工具包超过大小上限（{} MB）".format(
                                MAX_DOWNLOAD_BYTES // (1024 * 1024)
                            )
                        )
                    handle.write(chunk)
        os.replace(tmp_path, dest)
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
    log("下载完成 {:.1f} MB".format(total / (1024.0 * 1024.0)))


def _normalize(name, strip):
    """统一压缩包内路径并剥离顶层目录；返回 None 表示跳过。"""
    parts = [part for part in name.replace("\\", "/").split("/") if part not in ("", ".")]
    if strip:
        if len(parts) <= strip:
            return None
        parts = parts[strip:]
    if not parts or ".." in parts:
        return None
    return "/".join(parts)


def _match(relpath, includes):
    if not includes:
        return True
    for item in includes:
        if item.endswith("/"):
            if relpath == item.rstrip("/") or relpath.startswith(item):
                return True
        elif relpath == item:
            return True
    return False


def _safe_target(base_dir, relpath):
    base = os.path.abspath(base_dir)
    target = os.path.abspath(os.path.join(base, relpath))
    if target != base and not target.startswith(base + os.sep):
        raise InstallError("工具包包含非法路径：{}".format(relpath))
    return target


def _extract_zip(archive_path, target_dir, strip, includes, log):
    count = 0
    with zipfile.ZipFile(archive_path) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            relpath = _normalize(info.filename, strip)
            if not relpath or not _match(relpath, includes):
                continue
            target = _safe_target(target_dir, relpath)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
            count += 1
    return count


def _extract_tar(archive_path, target_dir, strip, includes, log):
    count = 0
    with tarfile.open(archive_path) as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            relpath = _normalize(member.name, strip)
            if not relpath or not _match(relpath, includes):
                continue
            source = tf.extractfile(member)
            if source is None:
                continue
            target = _safe_target(target_dir, relpath)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with source, open(target, "wb") as dst:
                shutil.copyfileobj(source, dst)
            count += 1
    return count


def _apply_artifact(artifact, work_dir, install_dir, log):
    url = artifact.get("url") or ""
    local_path = artifact.get("path") or ""
    mode = artifact.get("mode", "archive")
    target_rel = artifact.get("target") or ""
    filename = os.path.basename(urlparse(url).path) or "tool_package"

    if mode == "file":
        target = _safe_target(install_dir, target_rel)
        if local_path:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copyfile(local_path, target)
            log("已使用上传文件 {}".format(os.path.basename(local_path)))
        else:
            _download(url, target, log)
        os.chmod(target, 0o755)
        log("已保存可执行文件 {}".format(target_rel))
        return

    if local_path:
        archive_path = local_path
        log("使用上传的工具包 {}".format(os.path.basename(local_path)))
    else:
        archive_path = os.path.join(work_dir, filename)
        _download(url, archive_path, log)

    target_dir = _safe_target(install_dir, target_rel)
    os.makedirs(target_dir, exist_ok=True)
    strip = int(artifact.get("strip", 0))
    includes = artifact.get("include") or []

    if zipfile.is_zipfile(archive_path):
        count = _extract_zip(archive_path, target_dir, strip, includes, log)
    elif tarfile.is_tarfile(archive_path):
        count = _extract_tar(archive_path, target_dir, strip, includes, log)
    else:
        raise InstallError("无法识别的压缩格式：{}".format(filename))
    if count <= 0:
        raise InstallError("压缩包内未找到需要的内容：{}".format(filename))
    log("解压完成，共写入 {} 个文件".format(count))


def _chmod_binary(entry, install_dir):
    relpath = entry.get("bin_relpath")
    if not relpath:
        return None
    path = os.path.join(install_dir, relpath)
    if not os.path.isfile(path):
        raise InstallError("未找到可执行文件 {}".format(relpath))
    os.chmod(path, 0o755)
    return path


def _verify(entry, install_dir, log):
    args = entry.get("verify_args")
    path = os.path.join(install_dir, entry.get("bin_relpath") or "")
    if not (args and os.path.isfile(path)):
        return
    env = dict(os.environ)
    env["HOME"] = install_dir
    try:
        completed = subprocess.run(
            [path] + list(args),
            cwd=install_dir,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=60,
        )
    except Exception as exc:
        raise InstallError("执行校验失败：{}".format(exc))
    output = completed.stdout.decode("utf-8", "replace").strip()
    for line in output.splitlines()[:3]:
        log("校验输出 {}".format(line))
    if completed.returncode != 0:
        raise InstallError("工具自检失败，退出码 {}".format(completed.returncode))


def run_install(name, source_url=None, package_path=None):
    """执行一次安装；结果写入数据库，异常不外抛给调用方（由接口/日志呈现）。

    package_path 用于“上传工具包”场景：跳过下载，直接解压本地压缩包。
    """
    entry = resolver.entry(name)
    if not entry:
        raise ValueError("未知工具：{}".format(name))

    if entry.get("install_mode") == "local":
        store.begin_install(name)
        store.append_log(name, "该工具随源码分发，无需下载")
        store.finish_install(name, resolver.BACKEND_DIR)
        return {"status": "ready", "message": "内置工具已就绪"}

    install_dir = resolver.install_dir(entry)
    work_dir = os.path.join(resolver.root(), name, "_packages")
    artifacts = list(entry.get("artifacts") or [])
    if package_path:
        artifacts = [{"mode": "archive", "target": ".", "strip": 0, "path": package_path}]
    elif source_url and artifacts:
        custom = dict(artifacts[0])
        custom["url"] = source_url
        artifacts = [custom]

    def log(line):
        store.append_log(name, line)

    try:
        if not artifacts:
            raise InstallError("该工具没有可用的下载地址")
        store.begin_install(name, source_url or "")
        log("准备安装 {} {} 到 {}".format(entry["display_name"], entry["version"], install_dir))
        shutil.rmtree(install_dir, ignore_errors=True)
        os.makedirs(install_dir, exist_ok=True)
        os.makedirs(work_dir, exist_ok=True)

        for artifact in artifacts:
            _check_arch(artifact)
            _apply_artifact(artifact, work_dir, install_dir, log)

        _chmod_binary(entry, install_dir)
        _verify(entry, install_dir, log)
        store.finish_install(name, install_dir)
        log("安装完成")
        logger.info("工具库安装完成：%s", name)
        return {"status": "ready"}
    except Exception as exc:
        logger.exception("工具库安装失败：%s", name)
        shutil.rmtree(install_dir, ignore_errors=True)
        store.fail_install(name, exc if isinstance(exc, InstallError) else str(exc))
        return {"status": "error", "message": str(exc)}
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def uninstall(name):
    entry = resolver.entry(name)
    if not entry:
        raise ValueError("未知工具：{}".format(name))
    if entry.get("install_mode") == "local":
        raise InstallError("内置工具不支持卸载")
    shutil.rmtree(resolver.install_dir(entry), ignore_errors=True)
    if entry.get("builtin") is False:
        store.delete_custom(name)
    else:
        store.reset(name)
