import urllib3
import time
import requests
from app.config import Config
from pymongo import MongoClient
from requests.exceptions import ReadTimeout
from requests.cookies import RequestsCookieJar
from http.cookiejar import CookiePolicy

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


CONTENT_CHUNK_SIZE = 10 * 1024


UA = "Mozilla/5.0 (Windows NT 6.1; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/109.0.0.0 Safari/537.36"


proxies = {
    'https': "http://127.0.0.1:8080",
    'http': "http://127.0.0.1:8080"
}

SET_PROXY = False


class _NoCookiePolicy(CookiePolicy):
    """拒收一切 Cookie：保证连接池化后每个请求仍是"无 Cookie 干净请求"。

    fileLeak 的 404 基线差分等判定依赖两次请求环境一致，若 Session 自动
    保存并回带 Set-Cookie，基线与 payload 的环境将不一致。
    """

    # requests 提取响应 Cookie 时会读取这些标志（cookiejar.make_cookies）
    rfc2965 = False
    netscape = True

    def set_ok(self, cookie, request):
        return False

    def return_ok(self, cookie, request):
        return False

    def domain_return_ok(self, domain, request):
        return False

    def path_return_ok(self, path, request):
        return False


# 全项目共享的连接池 Session：复用 TCP/TLS 连接，省去每次请求重复握手。
# 关键约束（保证与旧的 requests 模块级调用行为 100% 一致）：
#   1. 无 Cookie 策略：不保存服务器 Set-Cookie（见 _NoCookiePolicy）
#   2. trust_env=False：不受进程环境变量里的代理影响，代理仍按请求显式传入
_shared_session = requests.Session()
_shared_session.cookies = RequestsCookieJar(policy=_NoCookiePolicy())
_shared_session.trust_env = False


# requests/models.py:824
def patch_content(response, timeout=None, max_bytes=None):
    """Content of the response, in bytes."""
    start_at = time.time()
    if response._content is False:
        # Read the contents.
        if response._content_consumed:
            raise RuntimeError("The content for this response was already consumed")

        if response.status_code == 0 or response.raw is None:
            response._content = None
        else:
            body = b''
            for part in response.iter_content(CONTENT_CHUNK_SIZE):
                body += part
                if max_bytes is not None and len(body) >= max_bytes:
                    body = body[:max_bytes]
                    response.close()
                    break
                if timeout is not None and time.time() - start_at >= timeout:
                    raise ReadTimeout(f"patch_content read http response timeout: {timeout}")
            response._content = body
    response._content_consumed = True
    # don't need to release the connection; that's been handled by urllib3
    # since we exhausted the data.
    return response._content


def http_req(url, method='get', **kwargs):
    session = kwargs.pop("session", None)
    max_bytes = kwargs.pop("max_bytes", None)
    if max_bytes is not None:
        max_bytes = max(1, int(max_bytes))
    kwargs.setdefault('verify', False)
    kwargs.setdefault('timeout', (10.1, 30.1))
    kwargs.setdefault('allow_redirects', False)

    headers = kwargs.get("headers", {})
    headers.setdefault("User-Agent", UA)
    # 不允许缓存
    headers.setdefault("Cache-Control", "max-age=0")

    kwargs["headers"] = headers
    kwargs["stream"] = True

    if "proxies" not in kwargs and Config.PROXY_URL:
        # 01：通用代理只用于未显式指定代理的 HTTP 请求，GitHub 使用独立入口。
        proxies['https'] = Config.PROXY_URL
        proxies['http'] = Config.PROXY_URL
        kwargs["proxies"] = proxies

    requester = session or _shared_session
    conn = getattr(requester, method)(url, **kwargs)

    timeout = kwargs.get("timeout")
    try:
        if isinstance(timeout, (list, tuple)) and len(timeout) > 1 and timeout[1]:
            timeout = timeout[1]
    except Exception:
        pass

    patch_content(conn, timeout, max_bytes=max_bytes)

    return conn


def github_http_req(url, **kwargs):
    """GitHub 搜索、仓库监控和 Token 检查专用请求，不继承系统通用代理。"""
    proxy_url = (Config.GITHUB_PROXY_URL or "").strip()
    # 01：显式覆盖三种代理键，防止空配置继承系统代理或进程环境代理。
    kwargs["proxies"] = {"http": proxy_url, "https": proxy_url, "all": ""}
    return http_req(url, **kwargs)


class ConnMongo(object):
    def __new__(self):
        if not hasattr(self, 'instance'):
            self.instance = super(ConnMongo, self).__new__(self)
            self.instance.conn = MongoClient(Config.MONGO_URL)
        return self.instance


def conn_db(collection, db_name = None):
    # 将 asset_ 系列表重定向到常规表（排除 asset_scope）
    asset_mapping = {
        'asset_site': 'site',
        'asset_domain': 'domain',
        'asset_ip': 'ip',
        'asset_cert': 'cert',
        'asset_service': 'service',
        'asset_fileleak': 'fileleak',
        'asset_url': 'url',
        'asset_vuln': 'vuln',
        'asset_npoc_service': 'npoc_service',
        'asset_cip': 'cip',
        'asset_nuclei_result': 'nuclei_result',
        'asset_stat_finger': 'stat_finger',
        'asset_wih': 'wih',
    }
    if collection in asset_mapping:
        collection = asset_mapping[collection]

    conn = ConnMongo().conn
    if db_name:
        return conn[db_name][collection]

    else:
        return conn[Config.MONGO_DB][collection]
