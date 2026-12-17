import base64
import time
from requests.exceptions import RequestException

from app.services.dns_query import DNSQueryBase
from app import utils
from app.utils.http_response import ExternalSourceError, response_json


class Query(DNSQueryBase):
    def __init__(self):
        super(Query, self).__init__()
        self.source_name = "hunter_qax"
        self.api_url = "https://hunter.qianxin.com/openApi/search"
        self.api_key = None
        self.page_size = 10
        self.max_page = 10

    def init_key(self, api_key=None, page_size=10, max_page=5):
        self.api_key = api_key
        self.page_size = page_size
        self.max_page = max_page

    def sub_domains(self, target):
        search = "domain.suffix=\"{}\"".format(target)

        param = {
            "search": base64.urlsafe_b64encode(search.encode("utf-8")),
            "page": 1,
            "page_size": self.page_size,
            "is_web": "1",
            "api-key": self.api_key
        }

        results = []

        curr_page = 1
        while True:
            self.logger.debug("hunter_qax target:{} page_size:{} curr_page:{}".format(target, self.page_size, curr_page))
            param["page"] = curr_page
            try:
                response = utils.http_req(
                    self.api_url, 'get', params=param,
                    timeout=(10.1, 60.1), max_bytes=5 * 1024 * 1024,
                )
                data = response_json(response, self.source_name, dict)

                code = data.get("code")
                if code == 40205:
                    self.logger.warning(
                        "hunter_qax API提示：{}".format(
                            data.get("message") or "请求受限"
                        )
                    )
                elif code != 200:
                    raise ExternalSourceError(
                        "hunter_qax API返回错误 code={}：{}".format(
                            code, data.get("message") or "未提供错误信息"
                        )
                    )

                payload = data.get("data")
                if not isinstance(payload, dict):
                    raise ExternalSourceError("hunter_qax返回JSON结构异常：缺少data")
                arr = payload.get("arr")
                if arr is None:
                    break
                if not isinstance(arr, list):
                    raise ExternalSourceError("hunter_qax返回JSON结构异常：arr不是列表")
            except (ExternalSourceError, RequestException) as exc:
                if not results:
                    raise
                self.logger.warning(
                    "hunter_qax第{}页失败，保留前{}页结果：{}".format(
                        curr_page, curr_page - 1, exc
                    )
                )
                break

            for item in arr:
                name = item.get("domain") if isinstance(item, dict) else None
                if isinstance(name, str) and name.endswith("." + target):
                    results.append(name)

            self.logger.debug(
                "hunter_qax target:{} page_size:{} curr_page:{} total:{} curr_size:{}".format(
                    target, self.page_size, curr_page, payload.get("total", 0), len(arr)))

            if len(arr) < self.page_size:
                break

            # 请求太多啦，稍后再试试
            time.sleep(2)
            curr_page += 1

            if curr_page > self.max_page:
                break

        return list(set(results))
