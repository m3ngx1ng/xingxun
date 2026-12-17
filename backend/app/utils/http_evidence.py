"""保存已采集HTTP内容，保留二进制字节并明确采集上限。"""
import base64


def capture_http(response, limit):
    # 01：不额外请求目标，复用抓取响应；不声称重建字节等同网络抓包。
    content = bytes(response.content or b'')
    body = content[:limit]
    request = getattr(response, 'request', None)
    request_body = getattr(request, 'body', None) or b''
    if isinstance(request_body, str):
        request_body = request_body.encode('utf-8')
    if not isinstance(request_body, bytes):
        request_body = b''
    headers = dict(getattr(response, '_xingxun_original_headers', response.headers))
    try:
        declared = int(headers.get('Content-Length', '0'))
    except (TypeError, ValueError):
        declared = 0
    truncated = len(content) >= limit or (not headers.get('Content-Encoding') and declared > len(body))
    request_line = '{} {} HTTP/1.1'.format(getattr(request, 'method', 'GET'), getattr(request, 'path_url', '/'))
    request_headers = dict(getattr(request, 'headers', {}) or {})
    version = {10: '1.0', 11: '1.1', 20: '2'}.get(getattr(getattr(response, 'raw', None), 'version', None), '1.1')
    response_line = 'HTTP/{} {} {}'.format(version, response.status_code, response.reason or '')
    encoding = response.encoding or 'utf-8'
    try:
        text = body.decode(encoding, errors='replace')
    except LookupError:
        text = body.decode('utf-8', errors='replace')
    return {
        'request': request_line + '\r\n' + '\r\n'.join('{}: {}'.format(k, v) for k, v in request_headers.items()) + '\r\n\r\n' + request_body[:limit].decode('utf-8', errors='replace'),
        'response': response_line + '\r\n' + '\r\n'.join('{}: {}'.format(k, v) for k, v in headers.items()) + '\r\n\r\n' + text,
        'response_body_base64': base64.b64encode(body).decode('ascii'),
        'response_headers': headers, 'request_headers': request_headers,
        'url': response.url, 'body_bytes': len(body), 'capture_limit': limit,
        'truncated': bool(truncated), 'request_truncated': len(request_body) > limit,
        'representation': '依据requests解析结果重建；正文为解压后内容，二进制以base64为准，非网络抓包原始字节',
    }
