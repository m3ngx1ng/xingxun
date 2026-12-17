"""OpenAI 兼容的对话接口调用，不绑定任何具体供应商。"""
import time

import requests

from app import utils

logger = utils.get_logger()

RETRY_STATUS = (429, 500, 502, 503, 504)


class AgentError(RuntimeError):
    """模型调用失败；消息直接展示给用户。"""


def _error_message(response):
    try:
        data = response.json()
    except ValueError:
        return (response.text or '')[:200]
    error = data.get('error')
    if isinstance(error, dict) and error.get('message'):
        return str(error['message'])[:300]
    if isinstance(error, str):
        return error[:300]
    return str(data)[:300]


def _connection_hint(exc, base_url):
    """区分 DNS、拒绝连接与证书问题，便于直接定位；日志只记地址不记密钥。"""
    text = str(exc)
    logger.warning("模型接口连接失败：%s，原因：%s", base_url, text[:400])
    lowered = text.lower()
    if (
        'name or service not known' in lowered
        or 'nodename nor servname' in lowered
        or 'temporary failure in name resolution' in lowered
    ):
        return '无法解析模型接口域名，请检查容器 DNS 或改用 IP 地址'
    if 'connection refused' in lowered:
        return '模型接口拒绝连接，请确认服务已启动且监听地址允许容器访问'
    return '模型接口连接失败，请检查接口地址、网络与代理设置'


def _endpoint(base_url, path):
    return str(base_url or '').rstrip('/') + path


def chat(config, messages, tools):
    """调用 /chat/completions，返回 (assistant 消息, usage)。"""
    payload = {
        'model': config['model'],
        'messages': messages,
        'temperature': config['temperature'],
        'max_tokens': config['max_output_tokens'],
    }
    if tools:
        payload['tools'] = tools
        payload['tool_choice'] = 'auto'
    headers = {
        'Authorization': 'Bearer ' + config['api_key'],
        'Content-Type': 'application/json',
    }

    last_error = '模型接口调用失败'
    for attempt in range(3):
        try:
            response = requests.post(
                _endpoint(config['base_url'], '/chat/completions'),
                headers=headers, json=payload, timeout=config['timeout'],
            )
        except requests.Timeout:
            last_error = '模型接口请求超时（{} 秒），可在模型设置中调大超时'.format(config['timeout'])
        except requests.exceptions.SSLError as exc:
            logger.warning("模型接口 HTTPS 证书校验失败：%s", config['base_url'])
            raise AgentError('模型接口 HTTPS 证书校验失败，请检查网络代理或接口地址') from exc
        except requests.RequestException as exc:
            raise AgentError(_connection_hint(exc, config['base_url'])) from exc
        else:
            if response.status_code in RETRY_STATUS and attempt < 2:
                last_error = '模型接口返回 HTTP {}：{}'.format(
                    response.status_code, _error_message(response))
                time.sleep(2 * (attempt + 1))
                continue
            if response.status_code >= 400:
                raise AgentError('模型接口返回 HTTP {}：{}'.format(
                    response.status_code, _error_message(response)))
            try:
                data = response.json()
            except ValueError:
                raise AgentError('模型接口未返回 JSON，请确认接口地址指向 OpenAI 兼容服务')

            choices = data.get('choices') or []
            if not choices or not isinstance(choices[0].get('message'), dict):
                raise AgentError('模型接口返回内容缺少 choices[0].message')
            message = choices[0]['message']
            return {
                'content': message.get('content') or '',
                'tool_calls': message.get('tool_calls') or [],
            }, data.get('usage') or {}
        if attempt < 2:
            time.sleep(2 * (attempt + 1))
    raise AgentError(last_error)


def list_models(base_url, api_key, timeout=15):
    """拉取模型列表，供配置页选择；不支持该接口的服务返回空列表。"""
    try:
        response = requests.get(
            _endpoint(base_url, '/models'),
            headers={'Authorization': 'Bearer ' + api_key},
            timeout=timeout,
        )
    except requests.RequestException as exc:
        raise AgentError(_connection_hint(exc, base_url)) from exc
    if response.status_code >= 400:
        raise AgentError('模型接口返回 HTTP {}：{}'.format(
            response.status_code, _error_message(response)))
    try:
        data = response.json()
    except ValueError:
        raise AgentError('模型列表接口未返回 JSON')
    items = data.get('data')
    if not isinstance(items, list):
        return []
    names = [str(item.get('id')) for item in items if isinstance(item, dict) and item.get('id')]
    return sorted(set(names))
