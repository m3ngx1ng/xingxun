import logging
import time
import concurrent.futures
from requests.exceptions import RequestException
from app import utils
from app.config import Config
from app.utils.resource_control import clamp_concurrency
from app.utils.http_response import ExternalSourceError


class DNSQueryBase(object):
    def __init__(self):
        self.source_name = None
        self.enabled_by_default = True
        self.allow_partial_config = False
        self.logger = utils.get_logger()

    def init_key(self, **kwargs):
        """
        用来初始化各种key
        :param kwargs:
        :return:
        """
        raise NotImplementedError()

    def sub_domains(self, target):
        """
        根据子域名查询
        :param target:
        :return:
        """
        raise NotImplementedError()

    def query(self, target):
        t1 = time.time()
        self.logger.info("start query {} on {}".format(target, self.source_name))
        try:
            domains = self.sub_domains(target)
        except ExternalSourceError as e:
            self.logger.warning(
                "{}暂时不可用，已跳过本次查询：{}".format(
                    self.source_name, e
                )
            )
            return []
        except RequestException as e:
            self.logger.warning(
                "{}网络请求失败，已跳过本次查询：{}".format(
                    self.source_name, type(e).__name__
                )
            )
            return []
        except Exception as e:
            self.logger.error("{} error: {}".format(self.source_name, e))
            return []

        if not isinstance(domains, list):
            self.logger.warning("{} is not list".format(domains))
            return []

        """下面是过滤掉不合法的数据"""
        subdomains = []

        for domain in domains:
            domain = domain.strip("*.")
            domain = domain.lower()
            if not domain:
                continue

            if not domain.endswith(".{}".format(target)):
                continue

            # 删除掉过长的域名
            if len(domain) - len(target) >= Config.DOMAIN_MAX_LEN:
                continue

            if not utils.is_valid_domain(domain):
                continue

            # 屏蔽和谐域名和黑名单域名
            if utils.check_domain_black(domain):
                continue

            if utils.domain_parsed(domain):
                subdomains.append(domain)

        subdomains = list(set(subdomains))

        t2 = time.time()
        self.logger.info("end query {} on {}, source result:{}, real result:{} ({:.2f}s)".format(
            target, self.source_name, len(domains), len(subdomains), t2 - t1))

        return subdomains


def run_plugin(p, target) -> (str, list):
    """
    运行单个插件
    """
    logger = utils.get_logger()
    try:
        query_key = Config.QUERY_PLUGIN_CONFIG
        source_name = p.source_name
        source_config = query_key.get(source_name)
        if source_config is None and not p.enabled_by_default:
            logger.debug(f"skip {source_name}, explicit enable is required")
            return source_name, []

        if source_config is not None and not isinstance(source_config, dict):
            logger.warning(f"{source_name} config {source_config} is not dict")
            return source_name, []

        source_kwargs = dict(source_config or {})
        plugin_enable_flag = source_kwargs.pop("enable", p.enabled_by_default)
        if not plugin_enable_flag:
            logger.debug(f"skip {source_name}, enable is set false")
            return source_name, []

        if source_kwargs:
            if p.allow_partial_config or all(source_kwargs.values()):
                p.init_key(**source_kwargs)
            else:
                logger.debug(f"skip {source_name}, config is not set")
                return source_name, []

        results = p.query(target)
        logger.debug(f"run {source_name} target:{target}, result:{len(results)}")
        return source_name, results

    except Exception as e:
        error_str = str(e)
        if "please set fofa key" in error_str:
            logger.debug(error_str)
        else:
            logger.error(f"{p.source_name} error {type(e)} {error_str}")
        return source_name, []


def _run_plugin_with_context(plugin, target, task_id):
    utils.set_log_task_id(task_id)
    try:
        return run_plugin(plugin, target)
    finally:
        utils.clear_log_task_id()


# *****  执行域名查询插件
"""
返回: [{
    "domain": "www.baidu.com",
    "source": "crtsh"
}]
"""


def run_query_plugin(target, sources=None, known_ips=None):
    """
    批量运行子域名查询插件
    :param sources:
    :param target:
    :return:
    """
    if sources is None:
        sources = []

    plugins = utils.load_query_plugins(Config.dns_query_plugin_path)
    logger = utils.get_logger()
    ret = []
    subdomains = set()
    t1 = time.time()

    if sources:
        plugins = [p for p in plugins if p.source_name in sources]

    # Shodan免费InternetDB阶段复用常规域名爆破已获得的IP，
    # 避免根域名无A记录时直接跳过免费查询。
    for plugin in plugins:
        if plugin.source_name == "shodan" and hasattr(plugin, "set_known_ips"):
            plugin.set_known_ips(known_ips)

    logger.debug(f"load plugins len:{len(plugins)} sources: {sources}")

    max_workers = clamp_concurrency(
        len(plugins) or 1,
        env_name="XINGXUN_DNS_PLUGIN_MAX_CONCURRENCY",
        default_limit=8,
        hard_limit=32,
    )
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
        task_id = utils.get_log_task_id()
        futures = {
            executor.submit(_run_plugin_with_context, p, target, task_id): p
            for p in plugins
        }
        for future in concurrent.futures.as_completed(futures):
            source_name, results = future.result()
            for result in results:
                if result in subdomains:
                    continue

                item = {
                    "domain": result,
                    "source": source_name
                }
                ret.append(item)
                subdomains.add(result)

    t2 = time.time()
    logger.info("{} subdomains result {} ({:.2f}s)".format(target, len(subdomains), t2 - t1))
    return ret
