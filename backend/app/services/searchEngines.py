import re
from pyquery import PyQuery as pq
import time
from urllib.parse import parse_qs, quote, urljoin, urlparse
import base64
import requests
from app import utils

logger = utils.get_logger()

DEFAULT_SEARCH_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
SEARCH_REDIRECT_CODES = {301, 302, 303, 307, 308}
MAX_SEARCH_REDIRECTS = 3
DEFAULT_SO_QUERY_TEMPLATES = (
    'site:"{domain}"',
    'site:{domain} admin',
    'site:{domain} \u7ba1\u7406|\u540e\u53f0',
    'site:{domain} login',
    'site:{domain} api',
)
DEFAULT_BING_QUERY_TEMPLATES = (
    'site:{domain}',
    'site:{domain} admin',
    'site:{domain} \u7ba1\u7406|\u540e\u53f0',
    'site:{domain} \u767b\u9646|\u5bc6\u7801',
    'site:{domain} login',
    'site:{domain} manage',
    'site:{domain} dashboard',
    'site:{domain} api',
    'site:{domain} console',
)


def _query_templates(configured, defaults):
    """读取每行一个的查询模板；无有效配置时保持内置默认行为。"""
    if isinstance(configured, str):
        candidates = configured.splitlines()
    elif isinstance(configured, (list, tuple)):
        candidates = configured
    else:
        candidates = []

    templates = []
    for candidate in candidates:
        template = str(candidate or "").strip()
        if not template or "{domain}" not in template:
            continue
        if template not in templates:
            templates.append(template)
    return templates or list(defaults)


def _build_query(template, domain):
    return template.replace("{domain}", domain)


def _search_headers(cookie):
    from app.config import Config

    cookie = str(cookie or "").strip()
    if cookie.lower().startswith("cookie:"):
        cookie = cookie.split(":", 1)[1].strip()
    if "\r" in cookie or "\n" in cookie:
        logger.warning("搜索引擎Cookie包含换行符，已忽略")
        cookie = ""

    user_agent = str(
        getattr(Config, "SEARCH_ENGINE_USER_AGENT", "") or ""
    ).strip()
    headers = {
        "User-Agent": user_agent or DEFAULT_SEARCH_USER_AGENT,
        "Accept": (
            "text/html,application/xhtml+xml,application/xml;q=0.9,"
            "image/avif,image/webp,image/apng,*/*;q=0.8"
        ),
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Cache-Control": "max-age=0",
        "Upgrade-Insecure-Requests": "1",
    }
    if cookie:
        headers["Cookie"] = cookie
    return headers


def _load_session_cookies(headers, session, hostname):
    """将配置Cookie导入Session，后续由requests接收和发送更新值。"""
    cookie = headers.pop("Cookie", "")
    for item in cookie.split(";"):
        if not item.strip():
            continue
        name, separator, value = item.strip().partition("=")
        if not separator or not name:
            logger.warning("搜索引擎Cookie含无效条目，已忽略该条目")
            continue
        session.cookies.set(
            name, value, domain=hostname, path="/", secure=True
        )


def _unique_urls(urls):
    """仅做精确URL去重，不再合并路径结构相似的不同页面。"""
    result = []
    seen = set()
    for url in urls:
        try:
            normalized = utils.normal_url(url)
        except (TypeError, ValueError):
            logger.debug("忽略无法规范化的搜索结果URL：{}".format(url))
            continue
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        result.append(normalized)
    return result


def _is_360_url(url):
    hostname = (urlparse(url).hostname or "").lower()
    return hostname == "so.com" or hostname.endswith(".so.com")


def _url_in_domain(url, domain):
    """仅保留目标主域及其子域的HTTP(S) URL。"""
    try:
        parsed = urlparse(url)
        hostname = (parsed.hostname or "").lower().rstrip(".")
    except (TypeError, ValueError):
        return False
    domain = str(domain or "").lower().rstrip(".")
    return (
        parsed.scheme in {"http", "https"}
        and bool(domain)
        and (hostname == domain or hostname.endswith("." + domain))
    )


def _host_allowed(hostname, allowed_hosts):
    hostname = str(hostname or "").lower().rstrip(".")
    return any(
        hostname == allowed or hostname.endswith("." + allowed)
        for allowed in allowed_hosts
    )


def _display_redirect_url(url):
    parsed = urlparse(url)
    return "{}://{}{}".format(
        parsed.scheme,
        parsed.netloc,
        parsed.path or "/",
    )


def _request_search_page(url, headers, session, allowed_hosts, engine_name):
    current_url = url
    request_headers = dict(headers)
    visited_urls = set()
    response = None
    same_url_cookie_retried = False
    retrying_same_url = False
    for redirect_count in range(MAX_SEARCH_REDIRECTS + 1):
        if current_url in visited_urls and not retrying_same_url:
            logger.warning(
                "{}搜索检测到重复重定向地址，停止请求：{}".format(
                    engine_name, _display_redirect_url(current_url)
                )
            )
            return response, current_url
        if retrying_same_url:
            retrying_same_url = False
        else:
            visited_urls.add(current_url)
        response = utils.http_req(
            current_url,
            headers=request_headers,
            session=session,
            max_bytes=2 * 1024 * 1024,
        )
        if response.status_code not in SEARCH_REDIRECT_CODES:
            return response, current_url

        location = str(response.headers.get("Location", "") or "").strip()
        next_url = urljoin(current_url, location) if location else ""
        parsed = urlparse(next_url)
        if (
            not next_url
            or parsed.scheme != "https"
            or not _host_allowed(parsed.hostname, allowed_hosts)
        ):
            logger.warning(
                "{}搜索拒绝不受信任的重定向：HTTP {}，Location={}".format(
                    engine_name,
                    response.status_code,
                    _display_redirect_url(next_url) if next_url else "-",
                )
            )
            return response, current_url

        if next_url == current_url or next_url in visited_urls:
            if (
                next_url == current_url
                and response.headers.get("Set-Cookie")
                and not same_url_cookie_retried
            ):
                same_url_cookie_retried = True
                retrying_same_url = True
                logger.info(
                    "{}搜索收到Set-Cookie，等待3秒后重试当前地址一次：{}".format(
                        engine_name, _display_redirect_url(current_url)
                    )
                )
                time.sleep(3)
                continue
            logger.warning(
                "{}搜索返回重复重定向，可能是Cookie失效或触发验证，停止请求："
                "HTTP {}，{} -> {}".format(
                    engine_name,
                    response.status_code,
                    _display_redirect_url(current_url),
                    _display_redirect_url(next_url),
                )
            )
            return response, current_url

        logger.info(
            "{}搜索跟随站内重定向：HTTP {}，{} -> {}".format(
                engine_name,
                response.status_code,
                _display_redirect_url(current_url),
                _display_redirect_url(next_url),
            )
        )
        if redirect_count >= MAX_SEARCH_REDIRECTS:
            logger.warning("{}搜索重定向超过{}次，停止请求".format(
                engine_name, MAX_SEARCH_REDIRECTS
            ))
            return response, current_url

        request_headers["Referer"] = current_url
        current_url = next_url

    return response, current_url


class SoSearch(object):
    def __init__(self, keyword=None, page_num=6, target_domain=""):
        self.search_url = "https://www.so.com/s?q={keyword}&pn={page}"
        self.keyword = keyword
        self.page_num = page_num
        from app.config import Config
        self.headers = _search_headers(Config.SO_SEARCH_COOKIE)
        self.target_domain = target_domain
        self.default_interval = 3.0
        self.next_page_url = ""
        self.session = requests.Session()
        _load_session_cookies(self.headers, self.session, "www.so.com")
        self.current_page_url = "https://www.so.com/"
        self.allowed_hosts = {"so.com"}

    def request_page(self, url):
        headers = dict(self.headers)
        headers["Referer"] = self.current_page_url
        response, final_url = _request_search_page(
            url, headers, self.session, self.allowed_hosts, "360"
        )
        self.current_page_url = final_url
        return response

    def find_next_page_url(self, html):
        dom = pq(html)
        href = dom("#snext").attr("href")
        if not href:
            return ""
        next_url = urljoin(self.current_page_url, href)
        parsed = urlparse(next_url)
        if parsed.scheme != "https" or not _host_allowed(
            parsed.hostname, self.allowed_hosts
        ):
            logger.warning("忽略异常的360下一页链接：{}".format(next_url))
            return ""
        return next_url

    def match_urls(self, html):
        dom = pq(html)
        links = dom("h3.res-title a").items()
        
        urls = set()
        for link in links:
            # 真实浏览器结果中目标地址位于 data-mdurl，href 通常只是 so.com/link。
            href = (
                link.attr("data-mdurl")
                or link.attr("data-url")
                or link.attr("href")
            )
            if not href or not href.startswith("http"):
                continue
            
            try:
                if not re.match(r'^https?:/{2}\w.+$', href):
                    logger.info("忽略无效搜索结果URL：{}".format(href))
                    continue

                # data-url通常已是目标URL，不需要在范围校验前额外请求目标站。
                if not _is_360_url(href):
                    urls.add(href)
                    continue
                
                resp = utils.http_req(
                    href,
                    "get",
                    headers=self.headers,
                    session=self.session,
                    timeout=(5.1, 5.1),
                    max_bytes=256 * 1024,
                )
                location = resp.headers.get("Location", "").strip()
                if location:
                    real_url = urljoin(href, location)
                    if real_url.startswith(("http://", "https://")):
                        urls.add(real_url)
                        continue

                match = re.search(r'URL=[\'"]?([^\'">]+)[\'"]?', resp.text, re.I)
                if not match:
                    match = re.search(r'window\.location\.replace\([\'"]([^\'"]+)[\'"]\)', resp.text)
                
                if match:
                    real_url = urljoin(href, match.group(1).strip())
                    if real_url.startswith(("http://", "https://")):
                        urls.add(real_url)
            except Exception as e:
                logger.debug("360搜索跳转解析失败 {}: {}".format(href, e))
        return list(urls)

    def run(self):
        urls = []
        seen = set()
        no_new_pages = 0
        for page in range(1, self.page_num + 1):
            try:
                if page > 1:
                    time.sleep(self.default_interval)
                    if not self.next_page_url:
                        logger.info("360搜索第{}页后没有下一页链接，停止分页".format(page - 1))
                        break
                    url = self.next_page_url
                else:
                    url = self.search_url.format(page=1, keyword=quote(self.keyword))
                resp = self.request_page(url)
                
                if resp.status_code != 200:
                    logger.warning("360搜索第{}页请求失败，HTTP {}".format(page, resp.status_code))
                    break
                    
                _urls = self.match_urls(resp.text)
                self.next_page_url = self.find_next_page_url(resp.text)
                scoped_urls = [
                    url for url in _urls
                    if not self.target_domain or _url_in_domain(url, self.target_domain)
                ]
                new_urls = [url for url in scoped_urls if url not in seen]
                logger.info(
                    "360搜索第{}页：原始链接 {}，域内链接 {}，新增唯一URL {}".format(
                        page, len(_urls), len(scoped_urls), len(new_urls)
                    )
                )
                if not _urls: 
                    # 遇到无结果说明被限制或者到达末尾
                    break
                if not scoped_urls:
                    logger.warning(
                        "360搜索第{}页结果与site目标不符，可能被降级、"
                        "Cookie失效或触发验证，停止分页".format(page)
                    )
                    break
                if not new_urls:
                    no_new_pages += 1
                    logger.info(
                        "360搜索第{}页无新增域内URL，连续重复页 {}".format(
                            page, no_new_pages
                        )
                    )
                    if no_new_pages >= 2:
                        logger.info("360搜索连续2页无新增域内URL，停止重复分页")
                        break
                    continue
                no_new_pages = 0
                seen.update(new_urls)
                urls.extend(new_urls)
            except Exception as e:
                logger.warning("360搜索第{}页异常：{}".format(page, e))
                break 
                
        return urls


class BingSearch(object):
    def __init__(self, keyword=None, page_num=6, target_domain=""):
        # cn.bing.com 当前会将搜索请求重定向到 www.bing.com 首页，
        # 直接使用主站搜索入口才能保留 b_results 结果结构。
        self.search_url = "https://www.bing.com/search?q={keyword}&qs=n&form=QBRE&sp=-1&first={page}"
        self.num_pattern = re.compile(r'<span class="sb_count">([^<]+)</span>')
        self.pq_query = "#b_results > li h2 > a"
        self.keyword = keyword
        self.page_num = page_num
        from app.config import Config
        self.headers = _search_headers(Config.BING_SEARCH_COOKIE)
        self.target_domain = target_domain
        self.default_interval = 3
        self.search_result_num = 0
        self.first_html = ""
        self.next_page_url = ""
        self.session = requests.Session()
        self.current_page_url = "https://www.bing.com/"
        self.allowed_hosts = {"bing.com"}

    def request_page(self, url):
        headers = dict(self.headers)
        headers["Referer"] = self.current_page_url
        response, final_url = _request_search_page(
            url, headers, self.session, self.allowed_hosts, "必应"
        )
        self.current_page_url = final_url
        return response

    def find_next_page_url(self, html):
        dom = pq(html)
        href = dom("a.sb_pagN").attr("href")
        if not href:
            return ""
        next_url = urljoin(self.current_page_url, href)
        parsed = urlparse(next_url)
        if parsed.scheme != "https" or not _host_allowed(
            parsed.hostname, self.allowed_hosts
        ):
            logger.warning("忽略异常的必应下一页链接：{}".format(next_url))
            return ""
        return next_url

    def result_num(self):
        url = self.search_url.format(page=1, keyword=quote(self.keyword))
        response = self.request_page(url)
        if response.status_code != 200:
            logger.warning("必应搜索首页请求失败，HTTP {}".format(response.status_code))
            return 0
        html = response.text
        self.first_html = html
        self.next_page_url = self.find_next_page_url(html)
        result = re.findall(self.num_pattern, html)

        if result:
            # 第一种情况
            result_num = re.findall(r"共 ([\d,]*) 条", result[0])
            if result_num:
                num = int("".join(result_num[0].split(",")))
                self.search_result_num = num

            # 第二种情况
            else:
                result_num_2 = re.findall(r" ([\d,]*) 个结果", result[0])
                if result_num_2:
                    num = int("".join(result_num_2[0].split(",")))
                    self.search_result_num = num
                elif 'id="b_results"' in html:
                    self.search_result_num = self.page_num * 10
        else:
            if 'id="b_results"' in html:
                self.search_result_num = self.page_num * 10
            else:
                logger.warning("必应搜索未获得有效结果：{}".format(self.keyword))
                return 0

        return self.search_result_num

    def match_urls(self, html):
        if 'id="b_results"' not in html:
            raise Exception("必应搜索结果结构异常，可能触发验证或反爬")

        dom = pq(html)
        result_items = dom(self.pq_query).items()
        urls_result = [item.attr("href") for item in result_items]
        urls = set()
        for u in urls_result:
            if u and u.startswith(("http://", "https://")):
                parsed = urlparse(u)
                if (parsed.hostname or "").lower().endswith("bing.com"):
                    encoded = parse_qs(parsed.query).get("u", [""])[0]
                    if encoded.startswith("a1"):
                        try:
                            payload = encoded[2:]
                            payload += "=" * (-len(payload) % 4)
                            decoded = base64.urlsafe_b64decode(payload).decode("utf-8")
                            if decoded.startswith(("http://", "https://")):
                                u = decoded
                        except (ValueError, UnicodeDecodeError):
                            logger.debug("必应跳转链接解码失败：{}".format(u))
                urls.add(u)
        return list(urls)

    def run(self):
        self.result_num()
        logger.info("必应搜索估算结果 {}，关键词 {}".format(self.search_result_num, self.keyword))
        urls = []
        seen = set()

        # 没有找到直接return
        if self.search_result_num == 0:
            return urls

        for page in range(1, min(int(self.search_result_num / 10) + 2, self.page_num + 1)):
            try:
                if page == 1:
                    _urls = self.match_urls(self.first_html)
                else:
                    time.sleep(self.default_interval)
                    if not self.next_page_url:
                        logger.info("必应搜索第{}页后没有下一页链接，停止分页".format(page - 1))
                        break
                    url = self.next_page_url
                    response = self.request_page(url)
                    if response.status_code != 200:
                        logger.warning("必应搜索第{}页请求失败，HTTP {}".format(page, response.status_code))
                        break
                    html = response.text
                    _urls = self.match_urls(html)
                    self.next_page_url = self.find_next_page_url(html)
                scoped_urls = [
                    url for url in _urls
                    if not self.target_domain or _url_in_domain(url, self.target_domain)
                ]
                new_urls = [url for url in scoped_urls if url not in seen]
                logger.info(
                    "必应搜索第{}页：原始链接 {}，域内链接 {}，新增唯一URL {}".format(
                        page, len(_urls), len(scoped_urls), len(new_urls)
                    )
                )
                if not _urls:
                    break
                if not scoped_urls:
                    logger.warning(
                        "必应搜索第{}页结果与site目标不符，可能被降级、"
                        "Cookie失效或触发验证，停止分页".format(page)
                    )
                    break
                if not new_urls:
                    logger.info("必应搜索第{}页无新增域内URL，停止重复分页".format(page))
                    break
                seen.update(new_urls)
                urls.extend(new_urls)
            except Exception as e:
                logger.warning("必应搜索第{}页异常：{}".format(page, e))
                break
        return urls


def so_search(domain, page_num=6):
    from app.config import Config

    urls = []
    templates = _query_templates(
        getattr(Config, "SO_SEARCH_QUERY_TEMPLATES", ""),
        DEFAULT_SO_QUERY_TEMPLATES,
    )
    for index, template in enumerate(templates):
        keyword = _build_query(template, domain)
        try:
            if index:
                time.sleep(10)
            logger.info("360搜索语法 %s/%s 开始：%s", index + 1, len(templates), keyword)
            b = SoSearch(keyword, page_num=page_num, target_domain=domain)
            _new_urls = b.run()
            if not _new_urls:
                # 当前语法无结果时继续执行后续语法。
                logger.info("360搜索语法 %s/%s 无结果，继续下一条", index + 1, len(templates))
            urls.extend(_new_urls)
            logger.info("360搜索语法 %s/%s 完成，获得URL %s", index + 1, len(templates), len(_new_urls))
        except Exception as e:
            logger.warning("360搜索语法 %s/%s 失败：%s，继续下一条", index + 1, len(templates), e)
            continue

    urls = [u for u in urls if _url_in_domain(u, domain)]
    return _unique_urls(urls)


def bing_search(domain, page_num=5):
    from app.config import Config

    urls = []
    templates = _query_templates(
        getattr(Config, "BING_SEARCH_QUERY_TEMPLATES", ""),
        DEFAULT_BING_QUERY_TEMPLATES,
    )
    for index, template in enumerate(templates):
        keyword = _build_query(template, domain)
        try:
            if index:
                time.sleep(15)
            logger.info("必应搜索语法 %s/%s 开始：%s", index + 1, len(templates), keyword)
            b = BingSearch(keyword, page_num=page_num, target_domain=domain)
            result = b.run()
            urls.extend(result)
            logger.info("必应搜索语法 %s/%s 完成，获得URL %s", index + 1, len(templates), len(result))
        except Exception as e:
            logger.warning("必应搜索语法 %s/%s 失败：%s，继续下一条", index + 1, len(templates), e)
            continue
    urls = [u for u in urls if _url_in_domain(u, domain)]
    return _unique_urls(urls)


class SearchEngines(object):
    # *** 调用搜索引擎查找URL
    def __init__(self, base_domain):
        self.engines = [bing_search, so_search]
        self.base_domain = base_domain

    def run(self):
        urls = []
        for engine in self.engines:
            try:
                urls.extend(engine(self.base_domain))
                urls = _unique_urls(urls)
            except Exception as e:
                logger.exception(e)

        return urls


def search_engines(base_domain):
    s = SearchEngines(base_domain)
    return s.run()


if __name__ == '__main__':
    for x in so_search("qq.com", 6):
        print(x)
