import time
import json
from app import  utils
from app.config import Config
from .baseThread import BaseThread
from app.utils.resource_control import component_concurrency
from .fileLeak import Page, HTTPReq, URL
logger = utils.get_logger()


class PageFetch(BaseThread):
    def __init__(self, sites, concurrency=6, source_name="URL页面抓取"):
        super().__init__(sites, concurrency = concurrency)
        self.page_map = {}
        self.log_name = source_name

    def work(self, site):
        req = HTTPReq(URL(site, ""))
        req.req()
        page = Page(req)

        data = page.dump_json()

        self.page_map[site] = data

    def run(self):
        t1 = time.time()
        logger.info(
            "{}开始：候选URL {}，并发 {}".format(
                self.log_name, len(self.targets), self.concurrency
            ),
            extra={"log_title": self.log_name},
        )
        self._run()
        elapse = time.time() - t1
        summary = self.get_run_summary()
        logger.info(
            "{}完成：候选 {}，成功 {}，失败 {}，耗时 {:.2f} 秒".format(
                self.log_name, summary["total"], summary["success"],
                summary["failed"], elapse,
            ),
            extra={"log_title": self.log_name},
        )
        return self.page_map


def page_fetch(sites, concurrency=None, source_name="URL页面抓取"):
    concurrency = component_concurrency(
        concurrency, "XINGXUN_PAGE_FETCH_CONCURRENCY", 6, 32
    )
    s = PageFetch(sites, concurrency=concurrency, source_name=source_name)
    return s.run()



