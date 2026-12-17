"""只读工具：直接复用 MCP 插件的工具契约，并补充技能正文与附属文件的读取。"""
import json
import sys
from pathlib import Path

# 01：MCP 插件目录在源码根目录，Web 与 Worker 都需要先补齐导入路径。
PROJECT_ROOT = str(Path(__file__).resolve().parents[3])
if PROJECT_ROOT not in sys.path:
    sys.path.append(PROJECT_ROOT)

from mcp_plugin.protocol import TOOL_MAP, TOOLS, validate_arguments  # noqa: E402
from mcp_plugin.xingxun_adapter import execute  # noqa: E402

from app import utils  # noqa: E402
from app.agent import assets, findings  # noqa: E402

logger = utils.get_logger()

MAX_TOOL_TEXT = 12000
MAX_FILE_TEXT = 12000
DEFAULT_FILE_CHARS = 4000
LOAD_SKILL = 'load_skill'
READ_SKILL_FILE = 'read_skill_file'
RECORD_FINDING = 'record_finding'
HTTP_PROBE = 'http_probe'

# 风险等级：readonly 只读平台数据；controlled 需授权才可触达目标；write 只写平台自身发现库。
RISK_READONLY = 'readonly'
RISK_CONTROLLED = 'controlled'
RISK_WRITE = 'write'
PLATFORM_RISK = {
    LOAD_SKILL: RISK_READONLY,
    READ_SKILL_FILE: RISK_READONLY,
    RECORD_FINDING: RISK_WRITE,
    HTTP_PROBE: RISK_CONTROLLED,
}

LOAD_SKILL_SPEC = {
    'type': 'function',
    'function': {
        'name': LOAD_SKILL,
        'description': '读取平台已配置技能的完整正文与附属文件清单；技能索引在系统提示词中，与问题相关时先读取再执行。',
        'parameters': {
            'type': 'object',
            'properties': {
                'name': {'type': 'string', 'description': '技能名称，与索引中的名称一致'},
            },
            'required': ['name'],
            'additionalProperties': False,
        },
    },
}

READ_SKILL_FILE_SPEC = {
    'type': 'function',
    'function': {
        'name': READ_SKILL_FILE,
        'description': '读取技能附属文件的内容，按字符分段返回；二进制文件只返回大小说明。',
        'parameters': {
            'type': 'object',
            'properties': {
                'name': {'type': 'string', 'description': '技能名称'},
                'path': {'type': 'string', 'description': '技能目录内的相对路径，如 references/formats.md'},
                'offset': {'type': 'integer', 'minimum': 0, 'description': '起始字符位置，默认 0'},
                'length': {'type': 'integer', 'minimum': 1, 'maximum': MAX_FILE_TEXT,
                           'description': '读取字符数，默认 {}'.format(DEFAULT_FILE_CHARS)},
            },
            'required': ['name', 'path'],
            'additionalProperties': False,
        },
    },
}


RECORD_FINDING_SPEC = {
    'type': 'function',
    'function': {
        'name': RECORD_FINDING,
        'description': '把本次分析中确认的问题写入平台发现库，供人工复核。同一目标、类别与标题只保留一条并累加次数；不确定的结论请写入 summary 并说明证据不足。',
        'parameters': {
            'type': 'object',
            'properties': {
                'title': {'type': 'string', 'description': '问题标题，同一问题请保持措辞一致'},
                'target': {'type': 'string', 'description': '受影响目标，如域名、URL 或 IP:端口'},
                'category': {'type': 'string', 'description': '类别，如暴露面、弱口令、漏洞、配置缺陷'},
                'severity': {
                    'type': 'string',
                    'enum': list(findings.SEVERITIES),
                    'description': '严重级别',
                },
                'summary': {'type': 'string', 'description': '结论与依据，必须来自工具返回的数据'},
                'evidence': {
                    'type': 'object',
                    'description': '证据引用，可含 task_id、collection、record_id、field 等字段',
                },
            },
            'required': ['title', 'target', 'category', 'severity', 'summary'],
            'additionalProperties': False,
        },
    },
}

HTTP_PROBE_SPEC = {
    'type': 'function',
    'function': {
        'name': HTTP_PROBE,
        'description': '在已审批的授权范围内对目标做一次只读 HTTP 探测（GET/HEAD），返回状态码与少量响应头。没有生效授权会直接拒绝；不要用它做批量扫描。',
        'parameters': {
            'type': 'object',
            'properties': {
                'url': {'type': 'string', 'description': '要探测的完整 HTTP(S) 地址'},
                'method': {
                    'type': 'string',
                    'enum': ['GET', 'HEAD'],
                    'description': '请求方法，默认 GET',
                },
            },
            'required': ['url'],
            'additionalProperties': False,
        },
    },
}

PLATFORM_SPECS = (LOAD_SKILL_SPEC, READ_SKILL_FILE_SPEC, RECORD_FINDING_SPEC, HTTP_PROBE_SPEC)


def spec_map():
    """名称到工具声明的映射，供能力注册表按名称挑选声明。"""
    result = {}
    for item in TOOLS:
        result[item['name']] = {
            'type': 'function',
            'function': {
                'name': item['name'],
                'description': item['description'],
                'parameters': item['inputSchema'],
            },
        }
    for spec in PLATFORM_SPECS:
        result[spec['function']['name']] = spec
    return result


def specs(allowed=None):
    """转换成 OpenAI 的 function calling 工具声明。

    allowed 为 None 表示平台全部能力；给出列表时只暴露列表内的能力，
    用于按智能体定义收窄可用工具范围。
    """
    keys = None if allowed is None else {str(item) for item in allowed}
    has_skill = bool(assets.skill_index())
    result = []
    for name, spec in spec_map().items():
        if keys is not None and name not in keys:
            continue
        if name in (LOAD_SKILL, READ_SKILL_FILE) and not has_skill:
            continue
        result.append(spec)
    return result


def describe():
    """给前端展示的工具清单，不含参数细节。"""
    result = [{
        'name': item['name'],
        'description': item['description'],
        'risk': RISK_READONLY,
    } for item in TOOLS]
    for spec in PLATFORM_SPECS:
        function = spec['function']
        result.append({
            'name': function['name'],
            'description': function['description'],
            'risk': PLATFORM_RISK.get(function['name'], RISK_READONLY),
        })
    return result


def _check_skill_allowed(name, skill_names):
    if skill_names is not None and name not in {str(item) for item in skill_names}:
        raise ValueError('技能「{}」不在当前智能体的可用范围内'.format(name))


def _load_skill(arguments, skill_names=None):
    name = str(arguments.get('name') or '').strip()
    if not name:
        raise ValueError('请提供技能名称')
    _check_skill_allowed(name, skill_names)
    detail = assets.skill_detail(name)
    if not detail:
        available = '、'.join(item['name'] for item in assets.skill_index()) or '（暂无启用技能）'
        raise ValueError('技能「{}」不存在或未启用，可用技能：{}'.format(name, available))
    text = detail['content']
    files = detail.get('files') or []
    if files:
        lines = ['', '', '## 附属文件（用 read_skill_file 读取）']
        lines.extend('- {}（{} 字节）'.format(item['path'], item['size']) for item in files)
        text = text + '\n'.join(lines)
    return text


def _read_skill_file(arguments, skill_names=None):
    name = str(arguments.get('name') or '').strip()
    path = str(arguments.get('path') or '').strip()
    if not name or not path:
        raise ValueError('请提供技能名称与文件路径')
    _check_skill_allowed(name, skill_names)
    detail = assets.skill_detail(name)
    if not detail:
        raise ValueError('技能「{}」不存在或未启用'.format(name))

    document = assets.read_file(detail['id'], path)
    if not document:
        available = '、'.join(item['path'] for item in detail.get('files') or []) or '（无附属文件）'
        raise ValueError('技能「{}」没有文件 {}，可用文件：{}'.format(name, path, available))

    raw = document.get('data') or b''
    try:
        text = raw.decode('utf-8')
    except UnicodeDecodeError:
        return '二进制文件 {}（{} 字节），不返回内容；如需原文件请在平台技能列表中下载。'.format(
            path, len(raw))

    offset = arguments.get('offset', 0)
    length = arguments.get('length', DEFAULT_FILE_CHARS)
    if type(offset) is not int or offset < 0:
        raise ValueError('offset 必须是非负整数')
    if type(length) is not int or not 1 <= length <= MAX_FILE_TEXT:
        raise ValueError('length 必须是 1 到 {} 之间的整数'.format(MAX_FILE_TEXT))

    chunk = text[offset:offset + length]
    if not chunk:
        return '（已到文件末尾，文件共 {} 字符）'.format(len(text))
    if offset + length < len(text):
        chunk += '\n（还有 {} 字符未读，可加大 offset 继续）'.format(len(text) - offset - length)
    return chunk


def _record_finding(arguments, context=None):
    """写入平台发现库；重复项只累加次数，不覆盖人工复核结论。"""
    result = findings.record(arguments, run=context or {})
    if result.get('duplicate'):
        return '已存在相同发现（ID：{}，当前状态：{}），本次只累加出现次数。'.format(
            result['id'], findings.STATUS_LABELS.get(result.get('status'), result.get('status', '')))
    return '已写入发现库（ID：{}），当前状态为新发现，等待人工复核。'.format(result['id'])


def call(name, arguments, skill_names=None, context=None):
    """执行平台工具；参数校验与 MCP 插件共用同一套规则。

    skill_names 不为 None 时，技能读取被限制在定义列出的技能内。
    """
    if name in (LOAD_SKILL, READ_SKILL_FILE, RECORD_FINDING, HTTP_PROBE):
        if not isinstance(arguments, dict):
            raise ValueError('工具参数必须是对象')
        if name == LOAD_SKILL:
            return _load_skill(arguments, skill_names)
        if name == READ_SKILL_FILE:
            return _read_skill_file(arguments, skill_names)
        if name == HTTP_PROBE:
            # 01：受控探测单独放在执行器里，授权与范围校验都在那边完成。
            from app.agent import executor
            return executor.http_probe(arguments)
        return _record_finding(arguments, context)
    if name not in TOOL_MAP:
        raise ValueError('不存在的工具：{}'.format(name))
    validate_arguments(name, arguments)
    try:
        return execute(name, arguments)
    except ValueError:
        raise
    except Exception:
        # 02：连接类异常不回传数据库地址与凭证。
        logger.exception('智能体工具执行失败：%s', name)
        raise RuntimeError('查询失败，请检查平台数据库连接与服务状态')


def text(value):
    """工具结果序列化为模型可读文本，超长截断并说明截断原因。"""
    # 01：字符串结果（命令输出、文件内容）直接返回，避免被 JSON 引号与 \n 转义污染。
    content = value if isinstance(value, str) else json.dumps(
        value, ensure_ascii=False, default=str)
    if len(content) <= MAX_TOOL_TEXT:
        return content
    return content[:MAX_TOOL_TEXT] + '\n（结果过长已截断，可缩小分页或改用 read_result 分段读取）'
