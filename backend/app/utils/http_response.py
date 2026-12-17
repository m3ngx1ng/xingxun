import json


class ExternalSourceError(RuntimeError):
    """外部情报源暂时不可用或返回了不符合约定的响应。"""


def _response_message(data):
    if not isinstance(data, dict):
        return ""
    for key in ("message", "errmsg", "error", "msg"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:300]
        if isinstance(value, dict):
            nested = value.get("message")
            if isinstance(nested, str) and nested.strip():
                return nested.strip()[:300]
    return ""


def response_json(response, source_name, expected_type=None, ok_statuses=(200,)):
    """校验第三方HTTP响应并返回JSON，错误信息不包含响应正文。"""
    status_code = getattr(response, "status_code", None)
    raw_text = getattr(response, "text", None)
    text = "" if raw_text is None else (raw_text or "")
    content_type = (getattr(response, "headers", {}) or {}).get(
        "Content-Type", "unknown"
    )

    parsed = None
    if raw_text is None or text.strip():
        try:
            parsed = response.json()
        except (ValueError, json.JSONDecodeError):
            parsed = None

    if status_code not in ok_statuses:
        detail = _response_message(parsed)
        suffix = "：{}".format(detail) if detail else ""
        raise ExternalSourceError(
            "{} HTTP {}{}".format(source_name, status_code, suffix)
        )

    if raw_text is not None and not text.strip():
        raise ExternalSourceError("{}返回空响应".format(source_name))
    if parsed is None:
        raise ExternalSourceError(
            "{}返回内容不是JSON（Content-Type: {}）".format(
                source_name, content_type
            )
        )
    if expected_type is not None and not isinstance(parsed, expected_type):
        if isinstance(expected_type, tuple):
            expected_name = "或".join(item.__name__ for item in expected_type)
        else:
            expected_name = expected_type.__name__
        raise ExternalSourceError(
            "{}返回JSON结构异常，期望{}".format(
                source_name, expected_name
            )
        )
    return parsed
