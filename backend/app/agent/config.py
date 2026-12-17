"""智能体模型配置：读写 system_config 中的 agent_config 并做类型校验。"""
import re
from urllib.parse import urlsplit

from app.utils.conn import conn_db

MASK = "********"

DEFAULTS = {
    "base_url": "https://api.openai.com/v1",
    "api_key": "",
    "model": "",
    "temperature": 0.2,
    # 01：按所用模型填写上下文与输出预算，不再限制对话轮次与历史条数。
    "context_limit": 128000,
    "max_output_tokens": 16384,
    "timeout": 60,
    "system_prompt": "",
    # 02：内置提示词模板：standard 标准分析，hack 渗透测试；自定义提示词非空时优先生效。
    "prompt_mode": "standard",
    # 03：用量预算：每日 token 上限为 0 表示不限制；单价按「元/千 token」计。
    "daily_token_limit": 0,
    "price_in": 0.0,
    "price_out": 0.0,
    # 04：主动执行策略：开启后工具库与受控探测的目标必须命中生效中的授权范围。
    "require_authorization": False,
    # 05：用户长期规则：所有会话注入系统提示词，优先级高于默认工作方式。
    "rules": "",
}

MAX_SYSTEM_PROMPT = 20000
MAX_RULES = 4000


def load():
    """读取已保存配置，缺省值补齐；读取失败按未配置处理。"""
    try:
        document = conn_db('system_config').find_one(
            {'_id': 'general_config'}, {'agent_config': 1}
        ) or {}
    except Exception:
        return dict(DEFAULTS)
    value = document.get('agent_config')
    result = dict(DEFAULTS)
    if isinstance(value, dict):
        result.update({key: item for key, item in value.items() if key in DEFAULTS})
    return result


def is_ready(config):
    """模型接口、密钥与模型名三者齐全才允许对话。"""
    return bool(config.get('base_url') and config.get('api_key') and config.get('model'))


def masked(config):
    """返回给前端时隐藏密钥，与其他配置页保持一致的掩码约定。"""
    result = dict(config)
    if result.get('api_key'):
        result['api_key'] = MASK
    return result


def _normalize_base_url(value):
    url = str(value or '').strip().rstrip('/')
    if not url:
        return ''
    parsed = urlsplit(url)
    try:
        port = parsed.port
    except ValueError:
        raise ValueError('模型接口地址端口无效')
    if (parsed.scheme not in ('http', 'https') or not parsed.hostname
            or parsed.username or parsed.password or parsed.query or parsed.fragment
            or any(char.isspace() for char in url)
            or (port is not None and not 1 <= port <= 65535)):
        raise ValueError('模型接口地址必须是无账号、查询参数及片段的 HTTP(S) 地址')
    return url


def normalize_settings(value, current=None):
    """校验并合并前端提交的配置；密钥为掩码时沿用已保存值。"""
    if not isinstance(value, dict):
        raise ValueError('模型配置必须是对象')
    result = dict(DEFAULTS)
    result.update(current or {})
    result.update({key: item for key, item in value.items() if key in DEFAULTS})

    result['base_url'] = _normalize_base_url(result['base_url'])

    api_key = result['api_key']
    if not isinstance(api_key, str):
        raise ValueError('模型密钥必须是字符串')
    api_key = api_key.strip()
    if api_key == MASK:
        api_key = (current or {}).get('api_key', '')
    if any(char.isspace() for char in api_key):
        raise ValueError('模型密钥不能包含空白字符')
    result['api_key'] = api_key

    model = result['model']
    if not isinstance(model, str):
        raise ValueError('模型名称必须是字符串')
    model = model.strip()
    if len(model) > 200 or not re.fullmatch(r'[A-Za-z0-9._:\-/]*', model):
        raise ValueError('模型名称只能包含字母、数字与 . _ : - /')
    result['model'] = model

    temperature = result['temperature']
    if type(temperature) not in (int, float) or not 0 <= temperature <= 2:
        raise ValueError('温度必须是 0 到 2 之间的数字')
    result['temperature'] = float(temperature)

    for key, low, high, label in (
        ('context_limit', 4000, 2000000, '最大上下文长度'),
        ('max_output_tokens', 256, 131072, '最大输出 token 数'),
        ('timeout', 5, 300, '请求超时'),
    ):
        number = result[key]
        if type(number) is not int or not low <= number <= high:
            raise ValueError('{}必须是 {} 到 {} 之间的整数'.format(label, low, high))

    if result['max_output_tokens'] >= result['context_limit']:
        raise ValueError('最大输出 token 数必须小于最大上下文长度')

    daily_limit = result['daily_token_limit']
    if type(daily_limit) is not int or not 0 <= daily_limit <= 10 ** 9:
        raise ValueError('每日 token 上限必须是非负整数，0 表示不限制')

    for key, label in (('price_in', '输入单价'), ('price_out', '输出单价')):
        price = result[key]
        if type(price) not in (int, float) or not 0 <= price <= 100000:
            raise ValueError('{}必须是 0 到 100000 之间的数字（元/千 token）'.format(label))
        result[key] = float(price)

    require_authorization = result['require_authorization']
    if type(require_authorization) is not bool:
        raise ValueError('主动执行授权策略必须是布尔值')

    prompt_mode = str(result['prompt_mode'] or '').strip() or 'standard'
    if prompt_mode not in ('standard', 'hack'):
        raise ValueError('内置提示词只能是标准分析或渗透测试')
    result['prompt_mode'] = prompt_mode

    prompt = result['system_prompt']
    if not isinstance(prompt, str):
        raise ValueError('系统提示词必须是字符串')
    prompt = prompt.strip()
    if len(prompt) > MAX_SYSTEM_PROMPT:
        raise ValueError('系统提示词不能超过 {} 字'.format(MAX_SYSTEM_PROMPT))
    result['system_prompt'] = prompt

    rules = result['rules']
    if not isinstance(rules, str):
        raise ValueError('长期规则必须是字符串')
    rules = rules.strip()
    if len(rules) > MAX_RULES:
        raise ValueError('长期规则不能超过 {} 字'.format(MAX_RULES))
    result['rules'] = rules

    return result
