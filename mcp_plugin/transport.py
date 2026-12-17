"""Flask Streamable HTTP 适配；配置及只读查询通过回调注入。"""
import hmac
import json
from urllib.parse import urlsplit

from flask import Blueprint, Response, request
from .protocol import VERSIONS, error, handle


def _origin(value):
    parsed = urlsplit(value)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname:
        raise ValueError('无效来源')
    return (parsed.scheme, parsed.hostname.lower(), parsed.port or (443 if parsed.scheme == 'https' else 80))


def create_blueprint(get_config, execute):
    blueprint = Blueprint('xingxun_mcp', __name__)

    @blueprint.after_request
    def no_cache(response):
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        return response

    def reply(payload, status=200):
        return Response(json.dumps(payload, ensure_ascii=False), status=status, content_type='application/json; charset=utf-8')

    @blueprint.route('/api/mcp', methods=['POST', 'GET', 'DELETE'], strict_slashes=False)
    def endpoint():
        # 01：每次读取数据库，跨进程禁用及轮换均无需等待配置缓存。
        try:
            config = get_config()
        except Exception:
            return reply({'error': 'MCP配置暂不可用'}, 503)
        if config.get('enable') is not True:
            return reply({'error': 'MCP插件未启用'}, 403)
        expected = config.get('api_token')
        authorization = request.headers.get('Authorization', '')
        supplied = authorization[7:] if authorization.startswith('Bearer ') else ''
        if (not isinstance(expected, str) or not expected or not supplied
                or not hmac.compare_digest(supplied.encode('utf-8'), expected.encode('utf-8'))):
            response = reply({'error': 'MCP访问令牌无效'}, 401)
            response.headers['WWW-Authenticate'] = 'Bearer realm="xingxun-mcp"'
            return response
        # 02：配置的公网地址优先，空地址使用当前服务来源；不开放跨站CORS。
        origin = request.headers.get('Origin')
        if origin:
            try:
                incoming = urlsplit(origin)
                if (incoming.path not in ('', '/') or incoming.query or incoming.fragment
                        or incoming.username or incoming.password
                        or _origin(origin) != _origin(config.get('api_url') or request.host_url)):
                    return reply({'error': '请求来源不允许'}, 403)
            except ValueError:
                return reply({'error': '请求来源不允许'}, 403)
        if request.method != 'POST':
            response = reply({'error': '本服务使用POST返回JSON，不提供SSE流或会话删除'}, 405)
            response.headers['Allow'] = 'POST'
            return response
        version = request.headers.get('MCP-Protocol-Version', '2025-03-26')
        if version not in VERSIONS:
            return reply({'error': '不支持的MCP协议版本'}, 400)
        if request.mimetype != 'application/json':
            return reply({'error': '需要application/json'}, 415)
        if not all(request.accept_mimetypes[mime] > 0 for mime in ('application/json', 'text/event-stream')):
            return reply({'error': 'Accept必须支持application/json和text/event-stream'}, 406)
        # 03：限制单请求大小，不能通过未知长度请求绕过。
        if request.content_length is not None and request.content_length > 65536:
            return reply({'error': '请求体过大'}, 413)
        raw = request.stream.read(65537)
        if len(raw) > 65536:
            return reply({'error': '请求体过大'}, 413)
        try:
            message = json.loads(raw.decode('utf-8'))
        except (ValueError, UnicodeError):
            return reply(error(None, -32700, 'JSON解析失败'), 400)
        result = handle(message, execute)
        if result is None:
            return Response(status=202)
        status = 400 if result.get('error', {}).get('code') == -32600 else 200
        return reply(result, status)

    return blueprint
