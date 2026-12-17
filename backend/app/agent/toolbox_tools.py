"""工具库执行适配器：把已安装的 nmap、nuclei 等二进制暴露给智能体。

安全约束：
- 只接受工具库中「已安装且可执行」的条目，二进制路径来自 resolver，不接受模型指定；
- 不用 shell，参数按白名单字符校验，逐个传给 argv，杜绝命令拼接；
- 输出落盘到工作空间，运行时只回传截断后的摘要；
- 固定超时，避免一个扫描拖死整个运行。
"""
import os
import re
import shlex
import shutil
import subprocess
import time

from app.agent import workspace
from app.config import Config

KEY_PREFIX = 'toolbox__'
MAX_OPTIONS = 20
MAX_OPTION_LEN = 64
MAX_OUTPUT = 12000
MIN_TIMEOUT = 10
MAX_TIMEOUT = 600
DEFAULT_TIMEOUT = 120
MAX_PROXY_TOKENS = 8

TARGET_RE = re.compile(r'^[A-Za-z0-9_.:/\-\[\]]{1,255}$')
OPTION_RE = re.compile(r'^[A-Za-z0-9_.\-=,:+/*\[\]]{1,64}$')
NAME_RE = re.compile(r'[^A-Za-z0-9_-]')


def key_of(name):
    return KEY_PREFIX + NAME_RE.sub('_', str(name or ''))[:48]


def installed_tools():
    """已安装且可执行的工具清单，供能力注册表与声明生成使用。"""
    from app.toolbox import store as toolbox_store
    items = []
    for row in toolbox_store.list_tools():
        if not row.get('installed') or not row.get('bin_path'):
            continue
        items.append({
            'name': row.get('name', ''),
            'display_name': row.get('display_name') or row.get('name', ''),
            'summary': row.get('summary', ''),
            'category': row.get('category', ''),
            'bin_path': row.get('bin_path', ''),
            'proxy_args': row.get('proxy_args') or '',
            'key': key_of(row.get('name')),
        })
    return items


def _spec(item):
    display = item['display_name']
    summary = item['summary'] or '安全工具'
    return {
        'type': 'function',
        'function': {
            'name': item['key'],
            'description': '{}（{}）。通过平台工具库的本地二进制执行，命令为「{} + options + target」。options 只接受常规参数，禁止管道与重定向；输出会保存到工作空间。'.format(
                display, summary, display),
            'parameters': {
                'type': 'object',
                'properties': {
                    'target': {
                        'type': 'string',
                        'description': '扫描目标：域名、IP、CIDR 或 URL，多个用英文逗号分隔',
                    },
                    'options': {
                        'type': 'array',
                        'items': {'type': 'string'},
                        'description': '命令行参数，例如 ["-sV", "-p", "1-1000"]；每项一个 token',
                    },
                    'timeout': {
                        'type': 'integer',
                        'minimum': MIN_TIMEOUT,
                        'maximum': MAX_TIMEOUT,
                        'description': '执行超时秒数，默认 {}'.format(DEFAULT_TIMEOUT),
                    },
                },
                'required': ['target'],
                'additionalProperties': False,
            },
        },
    }


def spec_map():
    return {item['key']: _spec(item) for item in installed_tools()}


def describe():
    return [{
        'name': item['key'],
        'name_label': item['display_name'],
        'description': item['summary'] or '安全工具',
        'risk': 'controlled',
        'source': item['bin_path'],
    } for item in installed_tools()]


def _clean_target(value):
    text = str(value or '').strip()
    if not text:
        raise ValueError('请提供扫描目标')
    parts = [item for item in re.split(r'[,\s]+', text) if item]
    if not parts or len(parts) > 50:
        raise ValueError('目标数量必须在 1 到 50 之间')
    for item in parts:
        if not TARGET_RE.match(item):
            raise ValueError('目标「{}」包含非法字符'.format(item))
    return ','.join(parts)


def _clean_options(value):
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError('options 必须是字符串数组')
    if len(value) > MAX_OPTIONS:
        raise ValueError('参数不能超过 {} 项'.format(MAX_OPTIONS))
    result = []
    for item in value:
        text = str(item or '').strip()
        if not text:
            continue
        if len(text) > MAX_OPTION_LEN or not OPTION_RE.match(text):
            raise ValueError('参数「{}」不合法；不允许管道、重定向与空格'.format(text[:40]))
        result.append(text)
    return result


def _proxy_tokens(value):
    """把用户在工具库填写的代理参数拆成 argv；不经过 shell，逐个传参。"""
    text = str(value or '').strip()
    if not text:
        return []
    try:
        tokens = shlex.split(text)
    except ValueError:
        raise ValueError('代理参数格式不正确，请检查引号是否成对')
    if len(tokens) > MAX_PROXY_TOKENS:
        raise ValueError('代理参数不能超过 {} 个 token'.format(MAX_PROXY_TOKENS))
    for item in tokens:
        if len(item) > 200 or any(char in item for char in ('\n', '\r', '\x00')):
            raise ValueError('代理参数不合法，请检查是否包含换行或空字符')
    return tokens


def call(key, arguments, context=None):
    """执行工具库二进制，返回可读摘要。"""
    if not isinstance(arguments, dict):
        raise ValueError('工具参数必须是对象')
    target_key = str(key or '').strip()
    item = next((row for row in installed_tools() if row['key'] == target_key), None)
    if not item:
        available = '、'.join(row['key'] for row in installed_tools()) or '（工具库中还没有已安装的工具）'
        raise ValueError('工具 {} 未安装或不可执行，可用工具：{}'.format(target_key, available))

    target = _clean_target(arguments.get('target'))
    options = _clean_options(arguments.get('options'))
    timeout = arguments.get('timeout', DEFAULT_TIMEOUT)
    if type(timeout) is not int or not MIN_TIMEOUT <= timeout <= MAX_TIMEOUT:
        raise ValueError('超时必须是 {} 到 {} 之间的整数秒'.format(MIN_TIMEOUT, MAX_TIMEOUT))

    # 01：平台开启「要求授权」时，目标必须命中生效中的授权范围。
    from app.agent import authorization
    authorization.assert_target(target.split(',')[0], item['key'])

    proxy_tokens = _proxy_tokens(item.get('proxy_args'))
    command = [item['bin_path']] + proxy_tokens + options + [target]
    # 02：每次执行用独立临时目录，避免并发运行互相清理对方的中间产物。
    run_tag = str((context or {}).get('run_id') or time.strftime('%Y%m%d%H%M%S'))
    work_dir = os.path.join(Config.TMP_PATH, 'agent_exec', run_tag)
    os.makedirs(work_dir, exist_ok=True)

    started = time.time()
    try:
        completed = subprocess.run(
            command, cwd=work_dir, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=timeout, check=False, text=True, encoding='utf-8', errors='replace',
        )
        output = completed.stdout or ''
        exit_code = completed.returncode
    except subprocess.TimeoutExpired as exc:
        partial = exc.stdout or ''
        if isinstance(partial, bytes):
            partial = partial.decode('utf-8', errors='replace')
        raise ValueError('{} 执行超过 {} 秒被终止；已产生 {} 字符输出，可缩小目标范围或调大 timeout'.format(
            item['display_name'], timeout, len(partial or '')))
    except (OSError, ValueError) as exc:
        raise ValueError('无法执行 {}：{}'.format(item['display_name'], str(exc)[:200]))
    finally:
        # 01：执行目录只用于中间产物，运行结束即清理，避免堆积。
        shutil.rmtree(work_dir, ignore_errors=True)

    elapsed = round(time.time() - started, 1)
    saved_path = ''
    if output.strip():
        conversation_id = str((context or {}).get('conversation_id') or '').strip()
        if conversation_id:
            stamp = time.strftime('%Y%m%d-%H%M%S')
            try:
                result = workspace.write(
                    conversation_id,
                    'scans/{}-{}.txt'.format(item['name'], stamp),
                    output[:workspace.MAX_TEXT_CHARS],
                    source=workspace.SOURCE_AGENT,
                    content_type='text/plain',
                )
                saved_path = result['path']
            except ValueError:
                saved_path = ''

    excerpt = output[:MAX_OUTPUT]
    if len(output) > MAX_OUTPUT:
        excerpt += '\n（输出过长已截断，共 {} 字符）'.format(len(output))

    shown = (['[代理参数]'] if proxy_tokens else []) + options + [target]
    lines = [
        '工具：{}（{}）'.format(item['display_name'], item['name']),
        '命令：{} {}'.format(item['display_name'], ' '.join(shown)),
        '退出码：{}，耗时：{} 秒'.format(exit_code, elapsed),
    ]
    if saved_path:
        lines.append('完整输出已保存到工作空间：{}'.format(saved_path))
    lines.append('')
    lines.append(excerpt or '（无输出）')
    if exit_code not in (0, 1):
        lines.append('')
        lines.append('提示：非零退出码通常表示参数错误或目标不可达，请结合输出判断。')
    return '\n'.join(lines)
