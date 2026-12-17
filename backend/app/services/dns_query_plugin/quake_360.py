from app.services.dns_query import DNSQueryBase
from app import utils
from app.utils.http_response import ExternalSourceError, response_json


class Query(DNSQueryBase):
    def __init__(self):
        super(Query, self).__init__()
        self.source_name = "quake_360"
        self.api_url = "https://quake.360.net/api/v3/search/quake_service"
        self.quake_token = None
        self.max_size = 500

    def init_key(self, quake_token=None, max_size=500):
        self.quake_token = quake_token
        self.max_size = max_size

    def sub_domains(self, target):
        # 文档 https://quake.360.net/quake/#/help?id=5e77423bcb9954d2f8a01656&title=%E4%BD%BF%E7%94%A8%E8%AF%B4%E6%98%8E
        json_data = {
            "query": "domain:\"{}\"".format(target),
            "include": ["service.http.host"],
            "start": 0,
            "size": self.max_size,
            "latest": True
        }
        headers = {
            "X-QuakeToken": self.quake_token
        }
        conn = utils.http_req(
            self.api_url, 'post', json=json_data, headers=headers,
            timeout=(30.1, 100.1), max_bytes=10 * 1024 * 1024,
        )
        data = response_json(conn, self.source_name, dict)

        if data.get("code") != 0:
            raise ExternalSourceError(
                "quake_360 API返回错误 code={}：{}".format(
                    data.get("code"), data.get("message") or data.get("msg") or "未知"
                )
            )
        if not isinstance(data.get("data"), list):
            raise ExternalSourceError("quake_360返回JSON结构异常：data不是列表")

        self.logger.debug("{}: target:{} meta:{}".format(
            self.source_name, target, data.get("meta", {})
        ))

        results = []
        items = data.get("data")
        for item in items:
            service = item.get("service") if isinstance(item, dict) else None
            http_info = service.get("http") if isinstance(service, dict) else None
            hostname = http_info.get("host") if isinstance(http_info, dict) else None
            if isinstance(hostname, str) and hostname.endswith("." + target):
                results.append(hostname)

        return list(set(results))
