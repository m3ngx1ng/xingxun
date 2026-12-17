"""隔离执行器：只在授权范围内发起只读 HTTP 探测，默认拒绝。

限制：
- 只允许 GET 与 HEAD，不发送请求体，不携带任何平台凭证；
- 每次请求前校验授权范围并解析为公网地址，重定向后重新校验；
- 只返回状态码、少量响应头与截断后的正文，超时固定，避免拖垮运行。
"""
import time
from urllib.parse import urljoin

import requests

from app.agent import authorization, scope

CAPABILITY = 'http_probe'
ALLOWED_METHODS = ('GET', 'HEAD')
TIMEOUT = 10
MAX_REDIRECTS = 2
MAX_BODY = 4000
KEEP_HEADERS = ('content-type', 'content-length', 'server', 'location',
                'x-powered-by', 'strict-transport-security')


def _body_excerpt(response):
    try:
        raw = response.raw.read(MAX_BODY * 4, decode_content=True)
    except (AttributeError, ValueError):
        return ''
    if not raw:
        return ''
    try:
        text = raw.decode('utf-8')
    except UnicodeDecodeError:
        text = raw.decode('latin-1', errors='replace')
    return text[:MAX_BODY]


def _checked_url(value, record):
    """全授权模式只做格式校验；按范围模式还要校验主机与公网解析。"""
    if record.get('full'):
        return scope.normalize_url(value)
    return scope.check_url(value, record.get('targets') or {})


def http_probe(arguments):
    """受控只读探测；未授权或目标不合规时直接抛错，由执行循环回填给模型。"""
    if not isinstance(arguments, dict):
        raise ValueError('工具参数必须是对象')
    url = str(arguments.get('url') or '').strip()
    if not url:
        raise ValueError('请提供要探测的 URL')
    method = str(arguments.get('method') or 'GET').strip().upper()
    if method not in ALLOWED_METHODS:
        raise ValueError('受控探测只支持 GET 与 HEAD')

    record = authorization.check_target(url, CAPABILITY)
    current = _checked_url(url, record)
    authorization.consume(record)

    started = time.time()
    response = None
    try:
        for _ in range(MAX_REDIRECTS + 1):
            response = requests.request(
                method, current, timeout=TIMEOUT, allow_redirects=False,
                stream=True, headers={'User-Agent': 'xingxun-agent/1.0'},
            )
            location = response.headers.get('Location')
            if response.status_code in (301, 302, 303, 307, 308) and location:
                # 01：每一跳都重新校验范围与公网解析，避免用跳转绕过授权。
                response.close()
                current = _checked_url(urljoin(current, location), record)
                authorization.consume(record)
                continue
            break
        else:
            raise ValueError('跳转次数超过 {} 次，已停止'.format(MAX_REDIRECTS))
    except requests.Timeout:
        raise ValueError('目标响应超时（{} 秒），已停止'.format(TIMEOUT))
    except requests.RequestException as exc:
        raise ValueError('请求失败：{}'.format(str(exc)[:200]))
    finally:
        if response is not None:
            response.close()

    headers = {
        key: value for key, value in response.headers.items()
        if key.lower() in KEEP_HEADERS
    }
    return {
        'url': current,
        'method': method,
        'status': response.status_code,
        'elapsed_ms': int((time.time() - started) * 1000),
        'headers': headers,
        'body_excerpt': _body_excerpt(response) if method == 'GET' else '',
        'authorization': record.get('name', ''),
        'note': '结果来自受控探测，仅作连通性与响应特征参考，不代表漏洞结论。',
    }
