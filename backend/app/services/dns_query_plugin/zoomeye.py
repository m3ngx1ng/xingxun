import time
from requests.exceptions import RequestException

from app.services.dns_query import DNSQueryBase
from app import utils
from app.utils.http_response import ExternalSourceError, response_json


class Query(DNSQueryBase):
    def __init__(self):
        super(Query, self).__init__()
        self.source_name = "zoomeye"
        self.api_url = "https://api.zoomeye.org/domain/search"
        self.api_key = None
        self.max_page = 20

    def init_key(self, api_key=None, max_page=20):
        self.api_key = api_key
        self.max_page = max_page

    def sub_domains(self, target):
        param = {
            "q": target,
            "page": 1,
            "type": "1",
        }

        headers = {
            "API-KEY": self.api_key
        }

        results = []

        curr_page = 1
        while True:
            self.logger.debug("zoomeye target:{} curr_page:{}".format(target, curr_page))
            param["page"] = curr_page
            try:
                conn = utils.http_req(
                    self.api_url, 'get', params=param, headers=headers,
                    timeout=(30.1, 50.1), max_bytes=10 * 1024 * 1024,
                )
                data = response_json(conn, self.source_name, dict)

                items = data.get("list")
                if not isinstance(items, list):
                    raise ExternalSourceError("zoomeye返回JSON结构异常：list不是列表")
            except (ExternalSourceError, RequestException) as exc:
                if not results:
                    raise
                self.logger.warning(
                    "zoomeye第{}页失败，保留前{}页结果：{}".format(
                        curr_page, curr_page - 1, exc
                    )
                )
                break
            if not items:
                break

            for item in items:
                name = item.get("name") if isinstance(item, dict) else None
                if isinstance(name, str) and name.endswith("." + target):
                    results.append(name)

            self.logger.debug(
                "zoomeye target:{} curr_page:{} total:{} curr_size:{}".format(
                    target, curr_page, data.get("total", 0), len(items)))

            # zoomeye 是每页返回30条数据
            if len(items) < 30:
                break

            # 请求太多啦，稍后再试试
            time.sleep(2)
            curr_page += 1

            if curr_page > self.max_page:
                break

        return list(set(results))
