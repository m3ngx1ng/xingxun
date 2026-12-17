"""MCP 配置校验；与 XINGXUN 运行环境解耦。"""
import re
from urllib.parse import urlsplit

DEFAULTS = {
    "enable": False, "transport": "stdio", "api_url": "",
    "api_token": "", "server_path": "", "request_timeout": 30,
}


def normalize_settings(value, current=None):
    # 01：只接受明确类型，避免字符串 false 被解释为开启。
    if not isinstance(value, dict):
        raise ValueError("MCP配置必须是对象")
    result = dict(DEFAULTS)
    result.update(current or {})
    result.update({key: val for key, val in value.items() if key in DEFAULTS})
    if type(result["enable"]) is not bool:
        raise ValueError("MCP启用状态必须是布尔值")
    if result["transport"] not in ("stdio", "streamable_http"):
        raise ValueError("MCP只支持 stdio 和 Streamable HTTP")
    timeout = result["request_timeout"]
    if type(timeout) is not int or not 1 <= timeout <= 300:
        raise ValueError("MCP超时必须是1到300之间的整数")
    for key in ("api_url", "api_token", "server_path"):
        if not isinstance(result[key], str):
            raise ValueError("MCP地址、令牌和脚本路径必须是字符串")
        result[key] = result[key].strip()
    if result["api_token"] == "********":
        result["api_token"] = (current or {}).get("api_token", "")
    token = result["api_token"]
    if token and not re.fullmatch(r"[A-Za-z0-9_-]{32,256}", token):
        raise ValueError("MCP令牌需为32到256位字母、数字、下划线或短横线，建议使用生成按钮")
    if result["enable"] and not token:
        raise ValueError("启用MCP前必须设置独立访问令牌")
    url = result["api_url"].rstrip("/")
    if url:
        parsed = urlsplit(url)
        try:
            port = parsed.port
        except ValueError:
            raise ValueError("MCP API地址端口无效")
        if (parsed.scheme not in ("http", "https") or not parsed.hostname
                or parsed.username or parsed.password or parsed.query or parsed.fragment
                or any(char.isspace() for char in url)
                or (port is not None and not 1 <= port <= 65535)):
            raise ValueError("MCP API地址必须是无账号、查询参数及片段的HTTP(S)地址")
        if not parsed.path.endswith("/api"):
            raise ValueError("MCP API地址应以 /api 结尾")
    result["api_url"] = url
    if len(result["server_path"]) > 500:
        raise ValueError("MCP脚本路径过长")
    return result
