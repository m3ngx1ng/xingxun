from app.services.dns_query import DNSQueryBase
from app import utils
import time


class Query(DNSQueryBase):
    def __init__(self):
        super(Query, self).__init__()
        self.source_name = "crtsh"
        self.api_url = "https://crt.sh/"

    def sub_domains(self, target):
        param = {
            "output": "json",
            "q": "%.{}".format(target),
            "exclude": "expired"   # 排除过期的证书
        }

        items = None
        last_error = ""
        for attempt in range(1, 4):
            try:
                response = utils.http_req(
                    self.api_url,
                    'get',
                    params=param,
                    timeout=(20.1, 40.1),
                    max_bytes=5 * 1024 * 1024,
                )
                if response.status_code != 200:
                    last_error = "HTTP {}".format(response.status_code)
                elif not (response.text or "").strip():
                    last_error = "返回内容为空"
                else:
                    try:
                        parsed = response.json()
                    except ValueError:
                        content_type = response.headers.get("Content-Type", "")
                        last_error = "返回内容不是JSON（Content-Type: {}）".format(
                            content_type or "unknown"
                        )
                    else:
                        if isinstance(parsed, list):
                            items = parsed
                            break
                        last_error = "JSON结构异常"
            except Exception as exc:
                last_error = "{}: {}".format(type(exc).__name__, exc)

            if attempt < 3:
                self.logger.info(
                    "crt.sh查询暂时失败，第{}次重试：{}".format(
                        attempt, last_error
                    )
                )
                time.sleep(attempt)

        if items is None:
            self.logger.warning(
                "crt.sh连续3次查询失败，已跳过本次情报源：{}".format(
                    last_error or "未知错误"
                )
            )
            return []

        results = []
        for item in items:
            if not isinstance(item, dict):
                continue
            for name in str(item.get("name_value", "")).split():
                name = name.strip().lower().lstrip("*.")
                if name.endswith("." + target):
                    results.append(name)

        return list(set(results))
