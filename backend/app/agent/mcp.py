"""外部 MCP 服务客户端：标准库实现 JSON-RPC 2.0，支持 stdio 与 Streamable HTTP。

配置由用户显式填写并保存在 system_config.agent_mcp_config，命令与地址都不来自
模型输出，避免模型借工具调用执行任意命令。
"""
import hashlib
import json
import os
import queue
import re
import subprocess
import threading
import time
import uuid
from urllib.parse import urlsplit

import requests

from app import utils
from app.utils.conn import conn_db

logger = utils.get_logger()

CONFIG_KEY = 'agent_mcp_config'
MASK = '********'
PROTOCOL_VERSION = '2025-06-18'
DEFAULT_TIMEOUT = 60
MAX_TIMEOUT = 300
MAX_TOOLS = 60
MAX_TOOL_TEXT = 12000
MAX_NAME = 32
MAX_DESCRIPTION = 300

NAME_RE = re.compile(r'^[A-Za-z0-9_-]{1,%d}$' % MAX_NAME)
SENSITIVE_RE = re.compile(r'token|key|secret|authorization|password|cookie', re.I)
ENTRY_KEYS = ('command', 'args', 'env', 'cwd', 'url', 'headers', 'description',
              'timeout', 'enabled', 'type')
TRANSPORTS = ('stdio', 'http', 'streamable-http')


class McpError(RuntimeError):
    """外部 MCP 调用失败；消息直接展示给用户。"""


def _empty():
    return {'mcpServers': {}}


def load():
    """读取已保存的 MCP 服务配置；读取失败按未配置处理，不影响对话。"""
    try:
        document = conn_db('system_config').find_one(
            {'_id': 'general_config'}, {CONFIG_KEY: 1}
        ) or {}
    except Exception:
        logger.exception('读取 MCP 服务配置失败')
        return _empty()
    value = document.get(CONFIG_KEY)
    servers = value.get('mcpServers') if isinstance(value, dict) else None
    return {'mcpServers': servers if isinstance(servers, dict) else {}}


def _text_map(value, label, current):
    """校验 env / headers 这类字符串映射，掩码值沿用已保存内容。"""
    if not isinstance(value, dict):
        raise ValueError('{} 必须是对象'.format(label))
    if len(value) > 40:
        raise ValueError('{} 条目过多'.format(label))
    result = {}
    for key, item in value.items():
        key = str(key).strip()
        if not key or len(key) > 100:
            raise ValueError('{} 的键名不能为空且不超过 100 字'.format(label))
        if not isinstance(item, str):
            raise ValueError('{} 的值必须是字符串'.format(label))
        text = item.strip()
        if text == MASK:
            text = str((current or {}).get(key, ''))
        result[key] = text
    return result


def _normalize_entry(name, entry, current=None):
    if not NAME_RE.match(name):
        raise ValueError('MCP 服务名称「{}」只能包含 1 到 {} 位字母、数字、下划线或短横线'.format(
            name, MAX_NAME))
    if not isinstance(entry, dict):
        raise ValueError('MCP 服务「{}」的配置必须是对象'.format(name))
    value = dict(current or {})
    value.update({key: item for key, item in entry.items() if key in ENTRY_KEYS})

    enabled = value.get('enabled', True)
    if type(enabled) is not bool:
        raise ValueError('MCP 服务「{}」的启用状态必须是布尔值'.format(name))
    timeout = value.get('timeout', DEFAULT_TIMEOUT)
    if type(timeout) is not int or not 1 <= timeout <= MAX_TIMEOUT:
        raise ValueError('MCP 服务「{}」的超时必须是 1 到 {} 之间的整数'.format(
            name, MAX_TIMEOUT))
    description = str(value.get('description') or '').strip()
    if len(description) > MAX_DESCRIPTION:
        raise ValueError('MCP 服务「{}」的描述不能超过 {} 字'.format(name, MAX_DESCRIPTION))

    command = str(value.get('command') or '').strip()
    url = str(value.get('url') or '').strip()
    if command and url:
        raise ValueError('MCP 服务「{}」不能同时配置 command 与 url'.format(name))
    if not command and not url:
        raise ValueError('MCP 服务「{}」必须配置 command（stdio）或 url（Streamable HTTP）'.format(name))

    kind = str(value.get('type') or '').strip().lower()
    if kind and kind not in TRANSPORTS:
        raise ValueError('MCP 服务「{}」只支持 stdio 与 Streamable HTTP，不支持旧版 SSE'.format(name))

    args = value.get('args') or []
    if not isinstance(args, list) or len(args) > 40:
        raise ValueError('MCP 服务「{}」的参数必须是数组且不超过 40 项'.format(name))
    args = [str(item) for item in args]

    cwd = str(value.get('cwd') or '').strip()

    result = {
        'enabled': enabled,
        'timeout': timeout,
        'args': args,
        'env': _text_map(value.get('env') or {}, '环境变量', (current or {}).get('env')),
        'headers': _text_map(value.get('headers') or {}, '请求头', (current or {}).get('headers')),
        'description': description,
    }
    if cwd:
        result['cwd'] = cwd

    if url:
        parsed = urlsplit(url)
        try:
            port = parsed.port
        except ValueError:
            raise ValueError('MCP 服务「{}」的地址端口无效'.format(name))
        if (parsed.scheme not in ('http', 'https') or not parsed.hostname
                or parsed.username or parsed.password or parsed.query or parsed.fragment
                or any(char.isspace() for char in url)
                or (port is not None and not 1 <= port <= 65535)):
            raise ValueError('MCP 服务「{}」的地址必须是无账号、查询参数及片段的 HTTP(S) 地址'.format(name))
        result['url'] = url
        result['type'] = 'http' if kind in ('', 'streamable-http') else kind
    else:
        if any(char.isspace() for char in command):
            raise ValueError('MCP 服务「{}」的 command 只能是单个可执行文件，参数请写入 args'.format(name))
        result['command'] = command
        result['type'] = 'stdio' if kind in ('', 'stdio') else kind
    return result


def normalize(value, current=None):
    """校验并合并前端提交的 mcpServers。"""
    if not isinstance(value, dict):
        raise ValueError('MCP 配置必须是对象')
    servers = value.get('mcpServers')
    if servers is None:
        servers = {}
    if not isinstance(servers, dict):
        raise ValueError('mcpServers 必须是对象')
    if len(servers) > 20:
        raise ValueError('MCP 服务最多配置 20 个')
    current_servers = (current or {}).get('mcpServers') or {}
    result = {}
    seen = {}
    for name, entry in servers.items():
        name = str(name).strip()
        key = name.replace('-', '_').lower()
        if key in seen:
            raise ValueError('MCP 服务「{}」与「{}」被视为同一个服务，请改名'.format(name, seen[key]))
        seen[key] = name
        result[name] = _normalize_entry(name, entry, current_servers.get(name))
    return {'mcpServers': result}


def masked(config):
    """返回给前端时隐藏疑似凭证的请求头与环境变量。"""
    result = _empty()
    for name, entry in (config.get('mcpServers') or {}).items():
        value = dict(entry)
        for key in ('env', 'headers'):
            mapping = value.get(key)
            if isinstance(mapping, dict):
                value[key] = {
                    item: (MASK if SENSITIVE_RE.search(str(item)) else val)
                    for item, val in mapping.items()
                }
        result['mcpServers'][name] = value
    return result


def _parse_payload(text, name):
    text = (text or '').strip()
    if not text:
        return None
    try:
        message = json.loads(text)
    except ValueError:
        logger.warning('MCP 服务 %s 返回非 JSON 内容：%s', name, text[:200])
        return None
    return message if isinstance(message, dict) else None


def _unwrap(message, name):
    error = message.get('error')
    if isinstance(error, dict):
        raise McpError('MCP 服务「{}」返回错误：{}'.format(
            name, str(error.get('message') or error)[:300]))
    if 'result' not in message:
        raise McpError('MCP 服务「{}」返回内容缺少 result'.format(name))
    return message['result']


class _StdioChannel:
    """逐行 JSON-RPC：写 stdin，读 stdout，stderr 只保留尾部用于报错。"""

    def __init__(self, name, entry):
        self.name = name
        self.command = entry.get('command', '')
        self.args = entry.get('args') or []
        self.env = entry.get('env') or {}
        self.cwd = entry.get('cwd') or None
        self.timeout = float(entry.get('timeout') or DEFAULT_TIMEOUT)
        self._process = None
        self._lines = queue.Queue()
        self._lock = threading.Lock()
        self._stderr = []

    def start(self):
        env = os.environ.copy()
        env.update({str(key): str(val) for key, val in self.env.items()})
        try:
            self._process = subprocess.Popen(
                [self.command] + [str(item) for item in self.args],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                cwd=self.cwd, env=env, text=True, encoding='utf-8', errors='replace',
                bufsize=1,
            )
        except (OSError, ValueError) as exc:
            raise McpError('无法启动 MCP 服务「{}」：{}'.format(self.name, exc)) from exc
        threading.Thread(target=self._pump, args=(self._process.stdout, True), daemon=True).start()
        threading.Thread(target=self._pump, args=(self._process.stderr, False), daemon=True).start()

    def _pump(self, stream, to_queue):
        try:
            for line in stream:
                if to_queue:
                    self._lines.put(line)
                else:
                    self._stderr.append(line.rstrip())
                    del self._stderr[:-5]
        except (OSError, ValueError):
            pass
        finally:
            if to_queue:
                self._lines.put(None)

    def _stderr_hint(self):
        tail = ' '.join(item for item in self._stderr if item)[-300:]
        return '，输出：' + tail if tail else ''

    def _send(self, payload):
        process = self._process
        if not process or process.poll() is not None:
            raise McpError('MCP 服务「{}」已退出{}'.format(self.name, self._stderr_hint()))
        try:
            with self._lock:
                process.stdin.write(json.dumps(payload, ensure_ascii=False) + '\n')
                process.stdin.flush()
        except (OSError, ValueError) as exc:
            raise McpError('MCP 服务「{}」写入失败：{}'.format(self.name, exc)) from exc

    def request(self, method, params=None, timeout=None):
        request_id = uuid.uuid4().hex
        payload = {'jsonrpc': '2.0', 'id': request_id, 'method': method}
        if params is not None:
            payload['params'] = params
        self._send(payload)
        limit = float(timeout or self.timeout)
        deadline = time.monotonic() + limit
        while True:
            remain = deadline - time.monotonic()
            if remain <= 0:
                raise McpError('MCP 服务「{}」响应超时（{} 秒）'.format(self.name, int(limit)))
            try:
                line = self._lines.get(timeout=remain)
            except queue.Empty:
                raise McpError('MCP 服务「{}」响应超时（{} 秒）'.format(self.name, int(limit)))
            if line is None:
                raise McpError('MCP 服务「{}」已退出{}'.format(self.name, self._stderr_hint()))
            message = _parse_payload(line, self.name)
            if message is None:
                continue
            if message.get('id') == request_id and ('result' in message or 'error' in message):
                return _unwrap(message, self.name)
            if message.get('id') is not None and message.get('method'):
                self._answer(message)

    def notify(self, method, params=None):
        payload = {'jsonrpc': '2.0', 'method': method}
        if params is not None:
            payload['params'] = params
        self._send(payload)

    def _answer(self, message):
        method = message.get('method')
        if method == 'ping':
            reply = {'jsonrpc': '2.0', 'id': message.get('id'), 'result': {}}
        else:
            reply = {'jsonrpc': '2.0', 'id': message.get('id'),
                     'error': {'code': -32601, 'message': '智能体暂不支持 {}'.format(method)}}
        try:
            self._send(reply)
        except McpError:
            logger.warning('MCP 服务 %s 的请求 %s 未回复', self.name, method)

    def close(self):
        process = self._process
        self._process = None
        if not process:
            return
        try:
            if process.stdin:
                process.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            process.terminate()
            process.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            try:
                process.kill()
            except OSError:
                pass


class _HttpChannel:
    """Streamable HTTP：POST JSON-RPC，响应可能是 JSON 或 SSE 流。"""

    def __init__(self, name, entry):
        self.name = name
        self.url = entry.get('url', '')
        self.headers = dict(entry.get('headers') or {})
        self.timeout = float(entry.get('timeout') or DEFAULT_TIMEOUT)
        self.session_id = ''

    def start(self):
        if not self.url:
            raise McpError('MCP 服务「{}」缺少地址'.format(self.name))

    def _post(self, payload, timeout):
        headers = {'Content-Type': 'application/json',
                   'Accept': 'application/json, text/event-stream'}
        headers.update(self.headers)
        if self.session_id:
            headers['Mcp-Session-Id'] = self.session_id
        try:
            response = requests.post(self.url, json=payload, headers=headers,
                                     timeout=timeout, stream=True)
        except requests.Timeout:
            raise McpError('MCP 服务「{}」响应超时（{} 秒）'.format(self.name, int(timeout)))
        except requests.RequestException as exc:
            raise McpError('MCP 服务「{}」连接失败：{}'.format(self.name, str(exc)[:200])) from exc
        session_id = response.headers.get('Mcp-Session-Id')
        if session_id:
            self.session_id = session_id
        if response.status_code >= 400:
            response.close()
            raise McpError('MCP 服务「{}」返回 HTTP {}'.format(self.name, response.status_code))
        if 'text/event-stream' in (response.headers.get('Content-Type') or ''):
            return self._read_stream(response, payload.get('id'))
        if response.status_code == 202:
            response.close()
            return None
        try:
            return response.json()
        except ValueError:
            raise McpError('MCP 服务「{}」未返回 JSON'.format(self.name))
        finally:
            response.close()

    def _read_stream(self, response, request_id):
        buffer = []
        try:
            for raw in response.iter_lines(decode_unicode=True):
                line = (raw or '').strip()
                if line.startswith('data:'):
                    buffer.append(line[5:].strip())
                    continue
                if line and not line.startswith(('event:', 'id:', ':')):
                    continue
                if not buffer:
                    continue
                message = _parse_payload('\n'.join(buffer), self.name)
                buffer = []
                if message and request_id is not None and message.get('id') == request_id:
                    return _unwrap(message, self.name)
            if buffer:
                message = _parse_payload('\n'.join(buffer), self.name)
                if message and request_id is not None and message.get('id') == request_id:
                    return _unwrap(message, self.name)
        except requests.RequestException as exc:
            raise McpError('MCP 服务「{}」流式读取失败：{}'.format(self.name, str(exc)[:200])) from exc
        finally:
            response.close()
        if request_id is not None:
            raise McpError('MCP 服务「{}」未返回结果'.format(self.name))
        return None

    def request(self, method, params=None, timeout=None):
        request_id = uuid.uuid4().hex
        payload = {'jsonrpc': '2.0', 'id': request_id, 'method': method}
        if params is not None:
            payload['params'] = params
        message = self._post(payload, float(timeout or self.timeout))
        if not isinstance(message, dict):
            raise McpError('MCP 服务「{}」未返回结果'.format(self.name))
        if message.get('id') != request_id:
            raise McpError('MCP 服务「{}」返回的响应 ID 不匹配'.format(self.name))
        return _unwrap(message, self.name)

    def notify(self, method, params=None):
        payload = {'jsonrpc': '2.0', 'method': method}
        if params is not None:
            payload['params'] = params
        try:
            self._post(payload, 15)
        except McpError:
            # 02：部分服务不实现初始化通知，失败不阻断后续调用。
            logger.warning('MCP 服务 %s 通知 %s 失败', self.name, method)

    def close(self):
        self.session_id = ''


class Session:
    """一个 MCP 服务的连接与工具清单。"""

    def __init__(self, name, entry):
        self.name = name
        self.entry = entry
        self.timeout = float(entry.get('timeout') or DEFAULT_TIMEOUT)
        self.channel = _HttpChannel(name, entry) if entry.get('url') else _StdioChannel(name, entry)
        self.tools = []

    def connect(self):
        self.channel.start()
        self.channel.request('initialize', {
            'protocolVersion': PROTOCOL_VERSION,
            'capabilities': {},
            'clientInfo': {'name': 'xingxun-agent', 'version': '1.0'},
        }, timeout=self.timeout)
        self.channel.notify('notifications/initialized')
        result = self.channel.request('tools/list', {}, timeout=self.timeout)
        items = (result or {}).get('tools') if isinstance(result, dict) else None
        tools = []
        for item in (items or [])[:MAX_TOOLS]:
            if not isinstance(item, dict):
                continue
            tool_name = str(item.get('name') or '').strip()
            if not tool_name:
                continue
            schema = item.get('inputSchema')
            if not isinstance(schema, dict):
                schema = {'type': 'object', 'properties': {}}
            tools.append({
                'name': tool_name,
                'description': str(item.get('description') or '')[:600],
                'input_schema': schema,
            })
        self.tools = tools
        return tools

    def call(self, tool_name, arguments):
        result = self.channel.request(
            'tools/call', {'name': tool_name, 'arguments': arguments}, timeout=self.timeout)
        return _result_text(result, self.name)

    def close(self):
        try:
            self.channel.close()
        except Exception:
            logger.warning('关闭 MCP 服务 %s 失败', self.name)


def _result_text(result, name):
    if not isinstance(result, dict):
        return json.dumps(result, ensure_ascii=False, default=str)[:MAX_TOOL_TEXT]
    chunks = []
    for item in result.get('content') or []:
        if isinstance(item, dict) and item.get('type') == 'text':
            chunks.append(str(item.get('text') or ''))
    text = '\n'.join(part for part in chunks if part).strip()
    if not text:
        text = json.dumps(result, ensure_ascii=False, default=str)
    if result.get('isError'):
        raise McpError('MCP 服务「{}」工具执行失败：{}'.format(name, text[:300]))
    if len(text) > MAX_TOOL_TEXT:
        text = text[:MAX_TOOL_TEXT] + '\n（结果过长已截断）'
    return text


def tool_name(server, tool):
    """OpenAI 函数名只允许字母数字下划线，超长时用哈希保唯一。"""
    raw = 'mcp__{}__{}'.format(server, tool)
    clean = re.sub(r'[^A-Za-z0-9_]', '_', raw)
    if len(clean) <= 64:
        return clean
    digest = hashlib.sha1(raw.encode('utf-8')).hexdigest()[:8]
    return '{}_{}'.format(clean[:55], digest)


class Bundle:
    """一次运行内的外部工具集合，负责名称映射、调用与资源回收。"""

    def __init__(self):
        self.sessions = []
        self._routes = {}
        self._specs = []

    def add(self, session):
        self.sessions.append(session)
        for tool in session.tools:
            name = tool_name(session.name, tool['name'])
            base = name
            index = 1
            while name in self._routes:
                index += 1
                name = '{}_{}'.format(base[:60], index)
            self._routes[name] = (session, tool['name'])
            self._specs.append({
                'type': 'function',
                'function': {
                    'name': name,
                    'description': (tool['description'] or 'MCP 服务 {} 提供的工具'.format(
                        session.name))[:800],
                    'parameters': tool['input_schema'],
                },
            })

    def specs(self):
        return list(self._specs)

    def has(self, name):
        return name in self._routes

    def call(self, name, arguments):
        route = self._routes.get(name)
        if not route:
            raise ValueError('未知的外部工具：{}'.format(name))
        if not isinstance(arguments, dict):
            raise ValueError('工具参数必须是对象')
        session, tool_name_ = route
        return session.call(tool_name_, arguments)

    def close(self):
        for session in self.sessions:
            session.close()
        self.sessions = []
        self._routes = {}
        self._specs = []


def open_bundle(config=None, names=None):
    """连接启用的服务；单个失败只记录，不阻断对话。

    names 为 None 表示全部已启用服务；给出列表时只连接列表内的服务。
    """
    config = config or load()
    bundle = Bundle()
    errors = []
    allowed = None if names is None else {str(item) for item in names}
    for name, entry in (config.get('mcpServers') or {}).items():
        if not isinstance(entry, dict) or entry.get('enabled') is False:
            continue
        if allowed is not None and name not in allowed:
            continue
        session = Session(name, entry)
        try:
            session.connect()
        except (McpError, OSError, ValueError) as exc:
            logger.warning('MCP 服务连接失败：%s，原因：%s', name, exc)
            session.close()
            errors.append({'name': name, 'error': str(exc)})
            continue
        bundle.add(session)
    return bundle, errors


def probe(name, entry, current=None):
    """测试单个服务：连接、列工具后立即关闭。"""
    name = str(name or '').strip()
    normalized = normalize({'mcpServers': {name: entry}}, current)
    session = Session(name, normalized['mcpServers'][name])
    tools = []
    error = ''
    try:
        tools = session.connect()
    except (McpError, OSError, ValueError) as exc:
        error = str(exc)
    finally:
        session.close()
    return {
        'name': name,
        'ok': not error,
        'error': error,
        'tools': [{'name': item['name'], 'description': item['description']} for item in tools],
    }
