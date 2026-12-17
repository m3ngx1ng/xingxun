import ipaddress
from urllib.parse import quote

from app import utils
from app.services.dns_query import DNSQueryBase
from app.utils.http_response import response_json


class Query(DNSQueryBase):
    def __init__(self):
        super(Query, self).__init__()
        self.source_name = "shodan"
        self.enabled_by_default = False
        self.allow_partial_config = True
        self.api_key = ""
        self.max_ips = 3
        self.max_page = 1
        self.known_ips = []

    def init_key(self, api_key="", max_ips=3, max_page=1):
        self.api_key = str(api_key or "").strip()
        self.max_ips = self._bounded_int(max_ips, 3, 1, 10)
        self.max_page = self._bounded_int(max_page, 1, 1, 5)

    def set_known_ips(self, known_ips):
        """复用常规域名爆破阶段已经解析出的公网IPv4。"""
        self.known_ips = list(dict.fromkeys(
            ip for ip in (
                self._public_ipv4(value) for value in (known_ips or [])
            ) if ip
        ))

    @staticmethod
    def _bounded_int(value, default, minimum, maximum):
        try:
            value = int(value)
        except (TypeError, ValueError):
            value = default
        return max(minimum, min(value, maximum))

    @staticmethod
    def _public_ipv4(value):
        try:
            ip = ipaddress.ip_address(str(value or "").strip())
        except ValueError:
            return ""
        if ip.version != 4 or not ip.is_global:
            return ""
        return str(ip)

    def _resolve_public_ips(self, target):
        ips = list(self.known_ips)
        if ips:
            self.logger.info(
                "Shodan InternetDB复用前序DNS结果：域名 %s，公网IPv4 %s",
                target,
                min(len(ips), self.max_ips),
            )

        if len(ips) < self.max_ips:
            url = "https://geonet.shodan.io/api/dns/{}".format(
                quote(target, safe="")
            )
            try:
                response = utils.http_req(
                    url,
                    timeout=(10.1, 20.1),
                    max_bytes=256 * 1024,
                )
                data = response_json(response, "Shodan GeoNet DNS", dict)
                for answer in data.get("answers", []):
                    if not isinstance(answer, dict) or answer.get("type") != "A":
                        continue
                    ip = self._public_ipv4(answer.get("value"))
                    if ip:
                        ips.append(ip)
            except Exception as exc:
                self.logger.warning(
                    "Shodan GeoNet DNS查询异常 %s：%s", target, exc
                )

        # GeoNet不可用或返回不完整时，补充项目自身DNS结果。
        if len(set(ips)) < self.max_ips:
            try:
                for value in utils.get_ip(target, attempts=2):
                    ip = self._public_ipv4(value)
                    if ip:
                        ips.append(ip)
            except Exception as exc:
                self.logger.warning(
                    "Shodan插件本地DNS解析异常 %s: %s",
                    target,
                    type(exc).__name__,
                )

        return list(dict.fromkeys(ips))[:self.max_ips]

    def _query_internetdb(self, target):
        results = []
        ips = self._resolve_public_ips(target)
        if not ips:
            self.logger.info("Shodan InternetDB跳过：%s 未解析到公网IPv4", target)
            return results

        for ip in ips:
            try:
                response = utils.http_req(
                    "https://internetdb.shodan.io/{}".format(ip),
                    timeout=(10.1, 30.1),
                    max_bytes=512 * 1024,
                )
                data = response_json(response, "Shodan InternetDB", dict)
                if not isinstance(data, dict) or data.get("error"):
                    continue
                results.extend(data.get("hostnames") or [])
            except Exception as exc:
                self.logger.warning(
                    "Shodan InternetDB查询异常 %s：%s", ip, exc
                )

        self.logger.info(
            "Shodan InternetDB完成：域名 %s，查询IP %s，候选域名 %s",
            target,
            len(ips),
            len(set(results)),
        )
        return results

    def _query_official_api(self, target):
        if not self.api_key:
            self.logger.info(
                "Shodan API Key未配置，已保留InternetDB结果并跳过官方API：%s",
                target,
            )
            return []

        results = []
        url = "https://api.shodan.io/shodan/host/search"
        for page in range(1, self.max_page + 1):
            try:
                response = utils.http_req(
                    url,
                    params={
                        "key": self.api_key,
                        "query": "hostname:{}".format(target),
                        "page": page,
                        "minify": "true",
                    },
                    timeout=(10.1, 60.1),
                    max_bytes=5 * 1024 * 1024,
                )
            except Exception as exc:
                self.logger.warning(
                    "Shodan官方API请求异常，已跳过：%s",
                    type(exc).__name__,
                )
                break

            try:
                data = response_json(response, "Shodan官方API", dict)
            except Exception as exc:
                self.logger.warning(
                    "Shodan官方API不可用，已跳过：%s", exc
                )
                break

            if not isinstance(data, dict) or data.get("error"):
                self.logger.warning("Shodan官方API返回错误，已跳过")
                break

            matches = data.get("matches") or []
            for item in matches:
                if not isinstance(item, dict):
                    continue
                results.extend(item.get("hostnames") or [])
                results.extend(item.get("domains") or [])

            if not matches:
                break

        self.logger.info(
            "Shodan官方API完成：域名 %s，查询页数上限 %s，候选域名 %s",
            target,
            self.max_page,
            len(set(results)),
        )
        return results

    def sub_domains(self, target):
        results = self._query_internetdb(target)
        results.extend(self._query_official_api(target))
        return sorted({
            str(domain).strip().lower()
            for domain in results
            if isinstance(domain, str) and domain.strip()
        })
