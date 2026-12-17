import time
from app.services import (
    add_domain_sources,
    build_domain_info,
    probe_http,
    BaseUpdateTask,
    save_domain_results,
)

from app.helpers import find_domain_by_task_id

from app import utils


logger = utils.get_logger()


class DomainSiteUpdate(object):
    def __init__(self, task_id: str, domains: list, source: str, options=None):
        self.task_id = task_id
        self.domains = domains
        self.source = source
        self.options = dict(options or {})
        self.domain_info_list = []
        self.available_sites = []
        self.base_update_task = BaseUpdateTask(self.task_id)

    def save_domain_info(self):
        domain_info_list = build_domain_info(
            self.domains,
            preserve_unresolved=True,
        )
        save_domain_results(self.task_id, domain_info_list, self.source)

        self.domain_info_list = domain_info_list

    def probe_sites(self):
        available_domains = []
        for domain_info_obj in self.domain_info_list:
            if not domain_info_obj.resolve_failed and domain_info_obj.ip_list:
                available_domains.append(domain_info_obj.domain)

        self.available_sites = probe_http(available_domains, 15)

    # 对域名进行检查，如果域名不在任务范围内，就不进行更新
    def set_and_check_domains(self):
        add_domain_sources(self.task_id, self.domains, self.source)
        requested_domains = set(self.domains)
        task_domains = set(find_domain_by_task_id(self.task_id))
        unresolved_query = utils.build_task_data_query(self.task_id)
        unresolved_query["resolve_failed"] = True
        retry_domains = set(
            utils.conn_db("domain").distinct("domain", unresolved_query)
        )
        self.domains = sorted(
            (requested_domains - task_domains)
            | (requested_domains & retry_domains)
        )

    def run(self):
        status_name = f"{self.source}_domain_update"

        self.set_and_check_domains()

        logger.info("start domain site update task_id: {}, len:{}, source: {}".format(self.task_id,
                                                                                      len(self.domains), self.source))
        self.base_update_task.update_task_field("status", status_name)

        t1 = time.time()
        self.save_domain_info()
        self.probe_sites()
        if self.available_sites:
            # 复用原任务的 Web 选项，但关闭 WIH，避免新域名再次递归发现。
            from app.services.commonTask import WebSiteFetch

            web_options = dict(self.options)
            web_options["web_info_hunter"] = False
            WebSiteFetch(
                task_id=self.task_id,
                sites=self.available_sites,
                options=web_options,
            ).run()
        elapse = time.time() - t1

        self.base_update_task.update_services(status_name, elapse)

        logger.info("end domain site update elapse {}".format(elapse))


# 将域名直接加到任务数据中，只加到域名和站点表中，
# 没有检验添加的域名是否在任务范围中
# 会检验域名是否已经存在任务中
def domain_site_update(task_id: str, domains: list, source: str, options=None):
    DomainSiteUpdate(task_id, domains, source, options=options).run()
