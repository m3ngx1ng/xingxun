import time
import re
from requests.exceptions import RequestException
from app.services.dns_query import DNSQueryBase
from app import utils
from app.utils.http_response import ExternalSourceError, response_json


class Query(DNSQueryBase):
    def __init__(self):
        super(Query, self).__init__()
        self.source_name = "virustotal"
        self.api_url = "https://www.virustotal.com/"
        self.api_key = None

    def init_key(self, api_key=None):
        self.api_key = api_key

    def sub_domains(self, target):
        first_url = "{}api/v3/domains/{}/subdomains?limit=40".format(self.api_url, target)
        headers = {
            "x-apikey": self.api_key
        }
        next_url = first_url
        results = []
        curr_page = 1
        while True:
            self.logger.debug("{} target:{} curr_page:{}".format(self.source_name, target, curr_page))
            try:
                conn = utils.http_req(
                    next_url, 'get', headers=headers, timeout=(20.1, 60.1),
                    max_bytes=10 * 1024 * 1024,
                )
                data = response_json(conn, self.source_name, dict)
                if data.get("error"):
                    error = data.get("error")
                    if isinstance(error, dict):
                        error = error.get("message") or error.get("code")
                    raise ExternalSourceError(
                        "virustotal API返回错误：{}".format(error or "未知")
                    )
            except (ExternalSourceError, RequestException) as exc:
                if not results:
                    raise
                self.logger.warning(
                    "virustotal第{}页失败，保留前{}页结果：{}".format(
                        curr_page, curr_page - 1, exc
                    )
                )
                break

            items = re.findall(r'"([^"]+)"', conn.text)

            for item in items:
                if item.endswith("." + target):
                    results.append(item)

            links = data.get("links")
            if not isinstance(links, dict):
                raise ExternalSourceError("virustotal返回JSON结构异常：缺少links")
            next_url = links.get("next")
            curr_page += 1
            if not next_url:
                break

            self.logger.debug(
                "{} count:{} next_url: {}".format(
                    self.source_name, (data.get("meta") or {}).get("count", 0), next_url))

            time.sleep(2)

        return list(set(results))
