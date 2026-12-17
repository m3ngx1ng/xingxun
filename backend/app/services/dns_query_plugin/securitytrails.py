from app.services.dns_query import DNSQueryBase
from app import utils
from app.utils.http_response import ExternalSourceError, response_json


class Query(DNSQueryBase):
    def __init__(self):
        super(Query, self).__init__()
        self.source_name = "securitytrails"
        self.api_url = "https://api.securitytrails.com/"
        self.api_key = None

    def init_key(self, api_key=None):
        self.api_key = api_key

    def sub_domains(self, target):
        params = {
            "children_only": "false",
            "include_inactive": "true",
        }

        url = "{}v1/domain/{}/subdomains".format(self.api_url, target)

        headers = {
            "Accept": "application/json",
            "APIKEY": self.api_key
        }

        conn = utils.http_req(url,
                              params=params,
                              headers=headers,
                              timeout=(20, 120),
                              max_bytes=5 * 1024 * 1024)
        data = response_json(conn, self.source_name, dict)
        message = data.get("message")
        if message:
            raise ExternalSourceError(
                "securitytrails API返回错误：{}".format(message)
            )
        items = data.get('subdomains')
        if not isinstance(items, list):
            raise ExternalSourceError(
                "securitytrails返回JSON结构异常：subdomains不是列表"
            )

        subdomains = []
        for item in items:
            if not isinstance(item, str):
                continue
            domain = "{}.{}".format(item, target)
            subdomains.append(domain)

        return list(set(subdomains))
