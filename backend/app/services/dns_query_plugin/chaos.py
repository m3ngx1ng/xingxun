from app.services.dns_query import DNSQueryBase
from app import utils
from app.utils.http_response import ExternalSourceError, response_json



class Query(DNSQueryBase):
    def __init__(self):
        super(Query, self).__init__()
        self.source_name = "chaos"
        self.api_url = "https://dns.projectdiscovery.io/"
        self.api_key = None

    def init_key(self, api_key=None):
        self.api_key = api_key

    def sub_domains(self, target):
        headers = {
            "Authorization": self.api_key
        }
        results = []
        url = "{}dns/{}/subdomains".format(self.api_url, target)
        response = utils.http_req(
            url, 'get', headers=headers, timeout=(20.1, 60.1),
            max_bytes=5 * 1024 * 1024,
        )
        items = response_json(response, self.source_name, dict)
        subdomains = items.get("subdomains")
        if not isinstance(subdomains, list):
            raise ExternalSourceError("chaos返回JSON结构异常：subdomains不是列表")
        for name in subdomains:
            if not isinstance(name, str):
                continue
            subdoamin = name + "." + target
            results.append(subdoamin)

        return list(set(results))
