import logging
from urllib.parse import urljoin

import requests

from app.config import Config


logger = logging.getLogger(__name__)


class RiskbirdException(Exception):
    pass


class RiskbirdTokenExpiredException(RiskbirdException):
    pass


class RiskbirdRiskControlException(RiskbirdException):
    pass


class RiskbirdClient:
    def __init__(self):
        self.token = (Config.RISKBIRD_TOKEN or "").strip()
        self.proxy_url = (Config.COMPANY_QUERY_PROXY_URL or "").strip()
        self.base_url = "https://riskbird.com"
        self.headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/138.0.0.0 Safari/537.36"
            ),
            "app-device": "WEB",
            "Accept": "application/json, text/plain, */*",
            "Origin": "https://riskbird.com",
            "Referer": "https://riskbird.com/",
            "Content-Type": "application/json",
            "Xs-Content-Type": "application/json",
        }
        self.cookies = {"token": self.token}
        self.proxies = None
        if self.proxy_url:
            self.proxies = {"http": self.proxy_url, "https": self.proxy_url}

    def _request(self, method, path, params=None, json_data=None, timeout=20):
        if not self.token:
            raise RiskbirdException("未配置风鸟 Token，请在系统设置中填写 Cookie 中的 token 值。")

        url = urljoin(self.base_url, path)
        try:
            response = requests.request(
                method,
                url,
                headers=self.headers,
                cookies=self.cookies,
                params=params,
                json=json_data,
                timeout=timeout,
                proxies=self.proxies,
            )
        except requests.exceptions.ProxyError:
            raise RiskbirdException("企业资产查询专用代理连接失败")
        except requests.exceptions.Timeout:
            raise RiskbirdException("风鸟请求超时")
        except requests.exceptions.RequestException as exc:
            raise RiskbirdException("风鸟网络异常: {}".format(exc))

        if response.status_code == 401:
            raise RiskbirdTokenExpiredException("风鸟 Token 已失效，请在系统设置中更新。")
        if response.status_code in {403, 419, 429}:
            raise RiskbirdRiskControlException("风鸟请求被风控或限流。")
        if response.status_code != 200:
            raise RiskbirdException(
                "风鸟请求失败, HTTP {}, {}".format(
                    response.status_code,
                    response.text[:160],
                )
            )

        try:
            data = response.json()
        except ValueError:
            raise RiskbirdException("风鸟返回了非 JSON 数据。")

        if isinstance(data, dict) and "code" in data:
            if data.get("code") not in {0, 200, 20000, "0", "200", "20000"}:
                raise RiskbirdException(
                    data.get("msg") or data.get("message") or "风鸟返回业务错误。"
                )
            return data.get("data")
        if isinstance(data, dict) and str(data.get("state", "")).lower() in {"error", "fail", "failed"}:
            raise RiskbirdException(data.get("message") or "风鸟返回业务错误。")
        return data

    def check_token(self):
        try:
            self._request(
                "GET",
                "/riskbird-api/api/v1/companies/fast-search",
                params={"limit": 1, "queryType": "1", "key": "腾讯"},
            )
            return True, "风鸟 Token 校验成功"
        except RiskbirdException as exc:
            return False, str(exc)

    def search_company(self, keyword, limit=10):
        keyword = (keyword or "").strip()
        if not keyword:
            return []
        data = self._request(
            "GET",
            "/riskbird-api/api/v1/companies/fast-search",
            params={"limit": min(max(int(limit), 1), 100), "queryType": "1", "key": keyword},
        ) or []

        candidates = self._extract_items(data)
        results = []
        for item in candidates:
            if not isinstance(item, dict):
                continue
            entid = item.get("entid") or item.get("entId") or item.get("ENTID")
            name = item.get("entName") or item.get("ENTNAME") or item.get("name")
            if not entid or not name:
                continue
            results.append({
                "entid": str(entid),
                "name": str(name),
                "status": item.get("entStatus") or item.get("ENTSTATUS"),
            })
        return results

    @staticmethod
    def _extract_items(data):
        """兼容风鸟不同接口的列表包装结构。"""
        if isinstance(data, list):
            return data
        if not isinstance(data, dict):
            return []
        for key in ("list", "records", "items", "rows", "result", "apiData"):
            value = data.get(key)
            if isinstance(value, list):
                return value
            if isinstance(value, dict):
                nested = RiskbirdClient._extract_items(value)
                if nested:
                    return nested
        return []

    def get_company_context(self, company_name, entid):
        data = self._request(
            "GET",
            "/api/ent/query",
            params={
                "entName": company_name,
                "entId": entid,
                "fuzzyId": "",
                "position": "",
            },
            timeout=30,
        ) or {}
        if data.get("state") == "limit:tourist" or not data.get("basicResult"):
            raise RiskbirdTokenExpiredException("风鸟 Token 已失效或当前账号无权查询企业详情。")

        basic_result = data.get("basicResult") or {}
        api_data = basic_result.get("apiData") or {}
        list_data = api_data.get("list") or {}
        if isinstance(list_data, list):
            list_data = list_data[0] if list_data else {}
        basic_info = (list_data.get("jbxxInfo") or {}) if isinstance(list_data, dict) else {}
        order_no = (
            data.get("orderNo")
            or basic_result.get("orderNo")
            or api_data.get("orderNo")
            or (data.get("detailResult") or {}).get("orderNo")
        )
        if not order_no:
            raise RiskbirdException("风鸟未返回企业查询订单号。")
        return {
            "order_no": str(order_no),
            "basic_info": basic_info,
            "raw": data,
        }

    def get_dimension_list(self, order_no, extract_type, max_pages=20):
        results = []
        page = 1
        page_size = 100
        while page <= max_pages:
            data = self._request(
                "POST",
                "/riskbird-api/api/v1/companies/dimension/list/{}".format(extract_type),
                json_data={
                    "filterCnd": 0,
                    "page": page,
                    "size": page_size,
                    "orderNo": order_no,
                    "sortField": "",
                    "filterMap": {},
                },
                timeout=30,
            ) or {}
            items = self._extract_items(data)
            if not items:
                break
            results.extend(items)
            total = 0
            if isinstance(data, dict):
                total = (
                    data.get("totalCount")
                    or data.get("total")
                    or data.get("count")
                    or 0
                )
                api_data = data.get("apiData")
                if isinstance(api_data, dict):
                    total = (
                        total
                        or api_data.get("totalCount")
                        or api_data.get("total")
                        or api_data.get("count")
                        or 0
                    )
            if len(items) < page_size or total and len(results) >= int(total):
                break
            page += 1
        return results
