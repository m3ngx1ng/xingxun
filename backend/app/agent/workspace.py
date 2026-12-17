"""对话工作空间：每个会话一个真实目录，Agent 与用户共用。

为什么用真实目录而不是数据库：
- 智能体写的脚本要能直接被解释器执行；
- 依赖必须能装到工作区（如 pip install --target .deps）；
- 用户上传的目标清单、扫描输出、报告都能直接下载。

目录布局：<WORKSPACE_PATH>/<conversation_id>/...
安全约束：路径必须落在会话目录内（realpath 校验），禁止绝对路径与 ..，
单文件有大小上限，列表会跳过依赖与缓存目录。
"""
import json
import mimetypes
import os
import shutil
import time

from app.config import Config

MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_TEXT_CHARS = 400000
DEFAULT_READ_CHARS = 6000
MAX_READ_CHARS = 20000
MAX_LIST_ITEMS = 300
MAX_DEPTH = 4

# 这些目录属于运行依赖或缓存，列表里不展示，避免刷屏。
HIDDEN_DIRS = {'.deps', '.venv', 'venv', '__pycache__', 'node_modules',
               '.git', '.cache', '.npm', '.local', 'site-packages'}
META_FILE = '.workspace_meta.json'

SOURCE_AGENT = 'agent'
SOURCE_USER = 'user'

WORKSPACE_LIST = 'workspace_list'
WORKSPACE_READ = 'workspace_read'
WORKSPACE_WRITE = 'workspace_write'
WORKSPACE_DELETE = 'workspace_delete'

_ROOTS = {}

SPECS = (
    {
        'type': 'function',
        'function': {
            'name': WORKSPACE_LIST,
            'description': '列出当前对话工作空间的文件（名称、大小、来源与更新时间）。',
            'parameters': {'type': 'object', 'properties': {}, 'additionalProperties': False},
        },
    },
    {
        'type': 'function',
        'function': {
            'name': WORKSPACE_READ,
            'description': '读取工作空间中的文本文件，按字符分段返回；适合读用户上传的资产清单、配置或上次脚本输出。',
            'parameters': {
                'type': 'object',
                'properties': {
                    'path': {'type': 'string', 'description': '相对路径，如 assets.txt 或 scans/nmap.txt'},
                    'offset': {'type': 'integer', 'minimum': 0, 'description': '起始字符位置，默认 0'},
                    'length': {'type': 'integer', 'minimum': 1, 'maximum': MAX_READ_CHARS,
                               'description': '读取字符数，默认 {}'.format(DEFAULT_READ_CHARS)},
                },
                'required': ['path'],
                'additionalProperties': False,
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': WORKSPACE_WRITE,
            'description': '在工作空间写入文本文件（同名覆盖），可用来保存脚本、报告、目标清单；写完可以直接用 run_command 执行脚本。',
            'parameters': {
                'type': 'object',
                'properties': {
                    'path': {'type': 'string', 'description': '相对路径，如 scripts/scan.py'},
                    'content': {'type': 'string', 'description': '完整文本内容'},
                },
                'required': ['path', 'content'],
                'additionalProperties': False,
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': WORKSPACE_DELETE,
            'description': '删除工作空间中的文件，用于清理过期结果。',
            'parameters': {
                'type': 'object',
                'properties': {'path': {'type': 'string', 'description': '相对路径'}},
                'required': ['path'],
                'additionalProperties': False,
            },
        },
    },
)


def now_text():
    return time.strftime('%Y-%m-%d %H:%M:%S')


def _root():
    """工作区根目录；优先共享数据卷，不可写时退回临时目录。"""
    if 'path' in _ROOTS:
        return _ROOTS['path']
    for candidate in (Config.WORKSPACE_PATH, os.path.join(Config.TMP_PATH, 'workspace')):
        try:
            os.makedirs(candidate, exist_ok=True)
            _ROOTS['path'] = candidate
            return candidate
        except OSError:
            continue
    raise ValueError('工作空间目录不可用，请检查数据卷挂载')


def normalize_path(value):
    """把用户/模型给的路径收敛成会话内相对路径。"""
    text = str(value or '').strip().replace('\\', '/')
    while text.startswith('./'):
        text = text[2:]
    text = text.lstrip('/')
    if not text:
        raise ValueError('请提供文件路径')
    if len(text) > 200:
        raise ValueError('路径不能超过 200 个字符')
    parts = text.split('/')
    if any(part in ('', '.', '..') for part in parts):
        raise ValueError('路径不能包含空目录、. 或 ..')
    for part in parts:
        if part.startswith('.'):
            raise ValueError('路径不能以点开头（保留给系统文件）')
    return text


def session_dir(conversation_id):
    """会话目录，不存在时创建。"""
    key = str(conversation_id or '').strip()
    if not key or not key.replace('-', '').isalnum():
        raise ValueError('会话标识无效，无法访问工作空间')
    path = os.path.join(_root(), key)
    os.makedirs(path, exist_ok=True)
    return path


def resolve(conversation_id, path):
    """把相对路径解析成绝对路径，并确保没有跳出会话目录。"""
    base = session_dir(conversation_id)
    relative = normalize_path(path)
    target = os.path.realpath(os.path.join(base, relative))
    root = os.path.realpath(base)
    if target != root and not target.startswith(root + os.sep):
        raise ValueError('路径超出了当前会话的工作空间')
    return target


def _read_meta(base):
    meta_path = os.path.join(base, META_FILE)
    if not os.path.isfile(meta_path):
        return {}
    try:
        with open(meta_path, 'r', encoding='utf-8') as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_meta(base, relative, source):
    meta = _read_meta(base)
    meta[relative] = {'source': source, 'at': now_text()}
    try:
        with open(os.path.join(base, META_FILE), 'w', encoding='utf-8') as handle:
            json.dump(meta, handle, ensure_ascii=False)
    except OSError:
        # 01：来源记录失败不影响文件本身，列表里按智能体产物展示。
        pass


def write(conversation_id, path, content, source=SOURCE_AGENT, content_type='text/plain'):
    """写入或覆盖文件；脚本、报告、清单都走这里。"""
    if isinstance(content, bytes):
        raw = content
    else:
        text = str(content if content is not None else '')
        if len(text) > MAX_TEXT_CHARS:
            raise ValueError('单个文件不能超过 {} 个字符'.format(MAX_TEXT_CHARS))
        raw = text.encode('utf-8')
    if len(raw) > MAX_FILE_BYTES:
        raise ValueError('单个文件不能超过 {} MB'.format(MAX_FILE_BYTES // (1024 * 1024)))

    target = resolve(conversation_id, path)
    base = session_dir(conversation_id)
    existed = os.path.exists(target)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    try:
        with open(target, 'wb') as handle:
            handle.write(raw)
    except OSError as exc:
        raise ValueError('写入失败：{}'.format(str(exc)[:160]))
    relative = normalize_path(path)
    _write_meta(base, relative, source)
    return {
        'path': relative,
        'size': len(raw),
        'created': not existed,
        'content_type': content_type or 'application/octet-stream',
    }


def read_document(conversation_id, path):
    """读取文件内容；不存在返回 None。"""
    target = resolve(conversation_id, path)
    if not os.path.isfile(target):
        return None
    try:
        size = os.path.getsize(target)
        if size > MAX_FILE_BYTES:
            raise ValueError('文件超过 {} MB，无法直接读取'.format(MAX_FILE_BYTES // (1024 * 1024)))
        with open(target, 'rb') as handle:
            raw = handle.read()
    except OSError as exc:
        raise ValueError('读取失败：{}'.format(str(exc)[:160]))
    relative = normalize_path(path)
    return {
        'path': relative,
        'size': len(raw),
        'data': raw,
        'content_type': mimetypes.guess_type(relative)[0] or 'application/octet-stream',
    }


def _visible(name):
    return not name.startswith('.') and name not in HIDDEN_DIRS


def list_files(conversation_id):
    """列出可见文件；跳过依赖与缓存目录。"""
    base = session_dir(conversation_id)
    meta = _read_meta(base)
    items = []
    for current, dirs, files in os.walk(base):
        depth = current[len(base):].count(os.sep)
        if depth >= MAX_DEPTH:
            dirs[:] = []
        dirs[:] = sorted(item for item in dirs if _visible(item))
        for name in sorted(files):
            if not _visible(name):
                continue
            absolute = os.path.join(current, name)
            relative = os.path.relpath(absolute, base).replace('\\', '/')
            try:
                stat = os.stat(absolute)
            except OSError:
                continue
            record = meta.get(relative) or {}
            items.append({
                'path': relative,
                'size': int(stat.st_size),
                'source': record.get('source', SOURCE_AGENT),
                'content_type': mimetypes.guess_type(relative)[0] or 'application/octet-stream',
                'created_at': time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(stat.st_ctime)),
                'updated_at': time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(stat.st_mtime)),
            })
            if len(items) >= MAX_LIST_ITEMS:
                return items
    return items


def delete(conversation_id, path):
    target = resolve(conversation_id, path)
    if not os.path.isfile(target):
        raise ValueError('文件不存在')
    try:
        os.remove(target)
    except OSError as exc:
        raise ValueError('删除失败：{}'.format(str(exc)[:160]))
    base = session_dir(conversation_id)
    meta = _read_meta(base)
    if meta.pop(normalize_path(path), None) is not None:
        try:
            with open(os.path.join(base, META_FILE), 'w', encoding='utf-8') as handle:
                json.dump(meta, handle, ensure_ascii=False)
        except OSError:
            pass
    return True


def delete_conversation(conversation_id):
    """删除会话时清理整个工作目录（含依赖与缓存）。"""
    key = str(conversation_id or '').strip()
    if not key:
        return
    path = os.path.join(_root(), key)
    if os.path.isdir(path):
        shutil.rmtree(path, ignore_errors=True)


def spec_map():
    return {item['function']['name']: item for item in SPECS}


# ---------------------------------------------------------------------------
# 工具执行
# ---------------------------------------------------------------------------

def _require_conversation(context):
    conversation_id = str((context or {}).get('conversation_id') or '').strip()
    if not conversation_id:
        raise ValueError('当前运行没有绑定会话，无法使用工作空间')
    return conversation_id


def _tool_list(arguments, context):
    conversation_id = _require_conversation(context)
    items = list_files(conversation_id)
    if not items:
        return '工作空间为空。可以用 workspace_write 写文件，用户也可以在对话页上传。'
    lines = ['工作空间文件（相对路径）：']
    for item in items:
        lines.append('- {}（{} 字节，{}）'.format(item['path'], item['size'], item['updated_at']))
    return '\n'.join(lines)


def _tool_read(arguments, context):
    conversation_id = _require_conversation(context)
    document = read_document(conversation_id, arguments.get('path'))
    if not document:
        raise ValueError('文件不存在：{}'.format(arguments.get('path')))
    raw = document.get('data') or b''
    try:
        text = raw.decode('utf-8')
    except UnicodeDecodeError:
        return '二进制文件 {}（{} 字节），不返回内容；可在对话页工作空间下载。'.format(
            document.get('path'), len(raw))

    offset = arguments.get('offset', 0)
    length = arguments.get('length', DEFAULT_READ_CHARS)
    if type(offset) is not int or offset < 0:
        raise ValueError('offset 必须是非负整数')
    if type(length) is not int or not 1 <= length <= MAX_READ_CHARS:
        raise ValueError('length 必须是 1 到 {} 之间的整数'.format(MAX_READ_CHARS))

    chunk = text[offset:offset + length]
    if not chunk:
        return '（已到文件末尾，文件共 {} 字符）'.format(len(text))
    if offset + length < len(text):
        chunk += '\n（还有 {} 字符未读，可加大 offset 继续）'.format(len(text) - offset - length)
    return chunk


def _tool_write(arguments, context):
    conversation_id = _require_conversation(context)
    result = write(conversation_id, arguments.get('path'), arguments.get('content'))
    return '已写入 {}（{} 字节）{}；可直接用 run_command 执行。'.format(
        result['path'], result['size'], '' if result['created'] else '，覆盖了同名文件')


def _tool_delete(arguments, context):
    conversation_id = _require_conversation(context)
    delete(conversation_id, arguments.get('path'))
    return '已删除 {}'.format(normalize_path(arguments.get('path')))


def call(name, arguments, context=None):
    if not isinstance(arguments, dict):
        raise ValueError('工具参数必须是对象')
    handlers = {
        WORKSPACE_LIST: _tool_list,
        WORKSPACE_READ: _tool_read,
        WORKSPACE_WRITE: _tool_write,
        WORKSPACE_DELETE: _tool_delete,
    }
    handler = handlers.get(name)
    if not handler:
        raise ValueError('不存在的工作空间工具：{}'.format(name))
    return handler(arguments, context)
