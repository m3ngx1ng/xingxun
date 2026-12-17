"""AI 客户端 stdio 桥接：Python 3.8+，只依赖标准库。"""
import json
import os
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # 01：避免重定向将独立访问令牌发往另一个地址。
        return None


class Bridge:
    def __init__(self, url, token, timeout=30):
        parsed = urlsplit(url)
        if (parsed.scheme not in ('http', 'https') or not parsed.hostname
                or parsed.username or parsed.password or parsed.query or parsed.fragment):
            raise ValueError('XINGXUN_MCP_URL必须是完整的HTTP(S) MCP地址')
        if not token or token == '********' or any(char.isspace() for char in token):
            raise ValueError('请提供真实的独立MCP令牌')
        if not 1 <= timeout <= 300:
            raise ValueError('XINGXUN_MCP_TIMEOUT应在1到300秒之间')
        self.url, self.token, self.timeout = url, token, timeout
        self.version = None
        self.opener = build_opener(NoRedirect())

    def send(self, message):
        headers = {'Authorization': 'Bearer ' + self.token,
                   'Accept': 'application/json, text/event-stream',
                   'Content-Type': 'application/json'}
        if self.version:
            headers['MCP-Protocol-Version'] = self.version
        data = json.dumps(message, ensure_ascii=False).encode('utf-8')
        if len(data) > 65536:
            raise ValueError('请求体过大')
        request = Request(self.url, data=data, headers=headers, method='POST')
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                if response.status == 202:
                    return None
                if response.headers.get_content_type() != 'application/json':
                    raise ValueError('MCP端点未返回JSON，请检查地址是否指向 /api/mcp')
                raw = response.read(8 * 1024 * 1024 + 1)
                if len(raw) > 8 * 1024 * 1024:
                    raise ValueError('MCP响应过大，请缩小查询页大小')
                result = json.loads(raw.decode('utf-8'))
        except HTTPError as exc:
            exc.close()
            hints = {401: '令牌无效', 403: '插件未启用或来源被拒绝', 404: '未部署MCP接口', 405: '方法不支持'}
            raise RuntimeError('MCP连接失败：HTTP {}，{}'.format(exc.code, hints.get(exc.code, '请检查服务配置'))) from exc
        except (URLError, OSError) as exc:
            raise RuntimeError('MCP连接失败：请检查服务地址、网络和TLS证书') from exc
        if not isinstance(result, dict) or result.get('jsonrpc') != '2.0':
            raise ValueError('MCP响应格式错误')
        if isinstance(message, dict) and message.get('method') == 'initialize':
            self.version = result.get('result', {}).get('protocolVersion')
        return result


def run(bridge, source, output, diagnostics):
    # 02：stdout仅包含逐行JSON-RPC；诊断信息输出至stderr。
    for line in source:
        if not line.strip():
            continue
        message = None
        try:
            message = json.loads(line)
            response = bridge.send(message)
        except (ValueError, RuntimeError, OSError) as exc:
            diagnostics.write(str(exc) + '\n')
            if isinstance(message, dict) and 'id' not in message:
                continue
            response = {'jsonrpc': '2.0', 'id': message.get('id') if isinstance(message, dict) else None,
                        'error': {'code': -32700 if message is None else -32000, 'message': str(exc)}}
        if response is not None:
            output.write(json.dumps(response, ensure_ascii=False) + '\n')
            output.flush()


def main():
    # 03：Windows客户端同样使用协议要求的UTF-8编码。
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    try:
        bridge = Bridge(os.environ.get('XINGXUN_MCP_URL', ''), os.environ.get('XINGXUN_MCP_TOKEN', ''),
                        int(os.environ.get('XINGXUN_MCP_TIMEOUT', '30')))
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    if '--check' in sys.argv[1:]:
        try:
            initialized = bridge.send({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
                                       'params': {'protocolVersion': '2025-06-18', 'capabilities': {},
                                                  'clientInfo': {'name': 'xingxun-check', 'version': '1.0.0'}}})
            if not initialized or 'error' in initialized:
                raise RuntimeError('MCP初始化失败')
            bridge.send({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
            result = bridge.send({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'})
            if not result or 'error' in result:
                raise RuntimeError('MCP工具列表查询失败')
            print('连接成功，工具：' + '、'.join(item['name'] for item in result['result']['tools']))
            return 0
        except (ValueError, RuntimeError, OSError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
    run(bridge, sys.stdin, sys.stdout, sys.stderr)
    return 0


if __name__ == '__main__':
    sys.exit(main())
