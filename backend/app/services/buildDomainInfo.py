import time
import threading
from app import  modules
from app import  utils
from .baseThread import BaseThread
from app.utils.resource_control import component_concurrency
logger = utils.get_logger()


class BuildDomainInfo(BaseThread):
    def __init__(self, domains, concurrency=6, preserve_unresolved=False):
        super().__init__(domains, concurrency=concurrency)
        self.domain_info_list = []
        self.preserve_unresolved = preserve_unresolved
        self.unresolved_domains = []
        self.result_lock = threading.Lock()

    def work(self, target):
        domain = target
        if hasattr(target, "domain"):
            domain = target.domain

        # 不记录日志
        ips = utils.get_ip(domain, log_flag=False, attempts=2)
        if not ips:
            with self.result_lock:
                self.unresolved_domains.append(domain)
                if self.preserve_unresolved:
                    self.domain_info_list.append(modules.DomainInfo(
                        domain=domain,
                        type="",
                        record=[],
                        ips=[],
                        resolve_failed=True,
                        resolve_message="二次DNS解析未获得A记录",
                    ))
            return

        cnames = utils.get_cname(domain, False, attempts=2)

        info = {
            "domain": domain,
            "type": "A",
            "record": ips,
            "ips": ips
        }

        if cnames:
            info["type"] = 'CNAME'
            info["record"] = cnames

        with self.result_lock:
            self.domain_info_list.append(modules.DomainInfo(**info))

    def run(self):
        t1 = time.time()
        logger.info(
            "开始构建域名信息：候选数 {}".format(len(self.targets))
        )
        self._run()
        elapse = time.time() - t1
        success_count = len(self.targets) - len(self.unresolved_domains)
        failed_sample = ", ".join(sorted(self.unresolved_domains)[:20]) or "-"
        logger.info(
            "域名信息构建完成：候选 {}，成功 {}，失败 {}，"
            "耗时 {:.2f} 秒，失败样例：{}".format(
                len(self.targets),
                success_count,
                len(self.unresolved_domains),
                elapse,
                failed_sample,
            )
        )

        return sorted(
            self.domain_info_list,
            key=lambda item: (item.resolve_failed, item.domain),
        )


def build_domain_info(domains, concurrency=None, preserve_unresolved=False):
    concurrency = component_concurrency(
        concurrency, "XINGXUN_DOMAIN_INFO_CONCURRENCY", 15, 64
    )
    p = BuildDomainInfo(
        domains,
        concurrency=concurrency,
        preserve_unresolved=preserve_unresolved,
    )
    return p.run()
