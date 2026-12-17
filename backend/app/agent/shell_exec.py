"""工作区命令执行：让智能体真正"做事"——跑脚本、装依赖、串联工具。

运行环境：
- 工作目录固定为当前会话的工作空间，脚本与产物都在这里；
- 只传白名单环境变量，不把平台凭据带进子进程；
- HOME/TMPDIR/PIP_CACHE 都指向会话目录，pip 安装不会污染系统；
- PYTHONPATH 默认包含 .deps，方便「装到工作区再直接 import」。

安全边界：
- 命令只在容器内执行，超时强制终止；
- 屏蔽明显破坏宿主/容器的命令（格式化磁盘、关停系统、fork 炸弹等）；
- 完整输出落盘到工作空间 logs/，对话里只回传截断摘要。
"""
import os
import re
import subprocess
import time

from app.agent import workspace

RUN_COMMAND = 'run_command'

MIN_TIMEOUT = 5
MAX_TIMEOUT = 600
DEFAULT_TIMEOUT = 180
MAX_COMMAND = 4000
MAX_OUTPUT = 14000

# 01：只保留必要变量，避免 MONGO_PASSWORD 之类的平台凭据进入子进程。
ENV_WHITELIST = (
    'PATH', 'LANG', 'LC_ALL', 'TZ', 'TERM', 'SSL_CERT_FILE', 'SSL_CERT_DIR',
    'HTTP_PROXY', 'HTTPS_PROXY', 'NO_PROXY', 'http_proxy', 'https_proxy', 'no_proxy',
    'GOPROXY', 'NPM_CONFIG_REGISTRY', 'PIP_INDEX_URL',
)

DANGEROUS_PATTERNS = (
    r'\bmkfs(\.\w+)?\s',
    r'\bdd\s+[^\n]*of=/dev/(sd|nvme|vd)',
    r'\brm\s+(-[a-zA-Z]*\s+)*/(\s|$)',
    r'\bchmod\s+-R\s+777\s+/(\s|$)',
    r'\b(shutdown|reboot|halt|poweroff)\b',
    r'\binit\s+0\b',
    r'>\s*/dev/(sd|nvme|vd)',
    r':\s*\(\s*\)\s*\{',
    r'\bkill\s+-9\s+1\b',
)

SPEC = {
    'type': 'function',
    'function': {
        'name': RUN_COMMAND,
        'description': (
            '在当前对话的工作空间里执行 shell 命令（bash），可直接运行脚本、安装依赖、串联工具。'
            '工作目录默认是会话工作空间根目录；执行 python 脚本用 python3 scripts/x.py，'
            '装依赖建议 pip install --target .deps 包名（已自动加入 PYTHONPATH）。'
            '返回退出码、耗时与截断输出，完整输出保存在 logs/ 下。'
        ),
        'parameters': {
            'type': 'object',
            'properties': {
                'command': {'type': 'string', 'description': '要执行的命令，支持管道、重定向与 && 串联'},
                'cwd': {'type': 'string', 'description': '相对工作空间的子目录，默认工作空间根目录'},
                'timeout': {
                    'type': 'integer',
                    'minimum': MIN_TIMEOUT,
                    'maximum': MAX_TIMEOUT,
                    'description': '超时秒数，默认 {}'.format(DEFAULT_TIMEOUT),
                },
            },
            'required': ['command'],
            'additionalProperties': False,
        },
    },
}


def spec_map():
    return {RUN_COMMAND: SPEC}


def _blocked(command):
    for pattern in DANGEROUS_PATTERNS:
        if re.search(pattern, command):
            return True
    return False


def _environment(session_path):
    env = {key: os.environ[key] for key in ENV_WHITELIST if key in os.environ}
    env.setdefault('PATH', '/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin')
    env.update({
        'HOME': session_path,
        'TMPDIR': os.path.join(session_path, '.tmp'),
        'PIP_CACHE_DIR': os.path.join(session_path, '.cache', 'pip'),
        'PIP_DISABLE_PIP_VERSION_CHECK': '1',
        'PYTHONUNBUFFERED': '1',
        'PYTHONIOENCODING': 'utf-8',
        'PYTHONPATH': os.path.join(session_path, '.deps'),
        'DEBIAN_FRONTEND': 'noninteractive',
    })
    os.makedirs(env['TMPDIR'], exist_ok=True)
    return env


def call(arguments, context=None):
    """执行命令；失败、超时都转成可读错误交回模型。"""
    if not isinstance(arguments, dict):
        raise ValueError('工具参数必须是对象')
    command = str(arguments.get('command') or '').strip()
    if not command:
        raise ValueError('请提供要执行的命令')
    if len(command) > MAX_COMMAND:
        raise ValueError('命令长度不能超过 {} 个字符'.format(MAX_COMMAND))
    if _blocked(command):
        raise ValueError('该命令包含被平台禁止的破坏性操作，已拒绝执行')

    timeout = arguments.get('timeout', DEFAULT_TIMEOUT)
    if type(timeout) is not int or not MIN_TIMEOUT <= timeout <= MAX_TIMEOUT:
        raise ValueError('超时必须是 {} 到 {} 之间的整数秒'.format(MIN_TIMEOUT, MAX_TIMEOUT))

    conversation_id = str((context or {}).get('conversation_id') or '').strip()
    if not conversation_id:
        raise ValueError('当前运行没有绑定会话，无法执行命令')

    session_path = workspace.session_dir(conversation_id)
    cwd = session_path
    relative_cwd = str(arguments.get('cwd') or '').strip()
    if relative_cwd:
        cwd = workspace.resolve(conversation_id, relative_cwd)
        if not os.path.isdir(cwd):
            raise ValueError('工作目录不存在：{}'.format(relative_cwd))
    os.makedirs(cwd, exist_ok=True)

    started = time.time()
    try:
        completed = subprocess.run(
            command, shell=True, cwd=cwd, env=_environment(session_path),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=timeout, check=False, text=True, encoding='utf-8', errors='replace',
        )
        output = completed.stdout or ''
        exit_code = completed.returncode
    except subprocess.TimeoutExpired as exc:
        partial = exc.stdout or ''
        if isinstance(partial, bytes):
            partial = partial.decode('utf-8', errors='replace')
        saved = _save_log(conversation_id, command, partial, 'timeout')
        raise ValueError('命令超过 {} 秒被终止{}。可缩小任务范围、分步执行或调大 timeout。'.format(
            timeout, '，已产生输出见 {}'.format(saved) if saved else ''))
    except OSError as exc:
        raise ValueError('无法执行命令：{}'.format(str(exc)[:200]))

    elapsed = round(time.time() - started, 1)
    saved = _save_log(conversation_id, command, output, str(exit_code)) if output.strip() else ''

    excerpt = output[:MAX_OUTPUT]
    if len(output) > MAX_OUTPUT:
        excerpt += '\n（输出过长已截断，共 {} 字符）'.format(len(output))

    lines = [
        '命令：{}'.format(command),
        '退出码：{}，耗时：{} 秒'.format(exit_code, elapsed),
    ]
    if saved:
        lines.append('完整输出：{}'.format(saved))
    lines.append('')
    lines.append(excerpt or '（无输出）')
    if exit_code != 0:
        lines.append('')
        lines.append('提示：非零退出码表示命令失败，请根据输出修正脚本或依赖后再试。')
    return '\n'.join(lines)


def _save_log(conversation_id, command, output, tag):
    """把完整输出落到工作空间，便于用户回看；失败不影响返回。"""
    stamp = time.strftime('%Y%m%d-%H%M%S')
    name = 'logs/cmd-{}-{}.log'.format(stamp, re.sub(r'\W+', '', tag)[:10] or 'run')
    body = '$ {}\n\n{}'.format(command, output)
    try:
        return workspace.write(
            conversation_id, name, body[:workspace.MAX_TEXT_CHARS],
            source=workspace.SOURCE_AGENT, content_type='text/plain',
        )['path']
    except ValueError:
        return ''
